"""Read card statements with the lines and the debit that cover them."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from sqlalchemy import ColumnElement, or_, select, tuple_
from sqlalchemy.orm import Session as DbSession
from sqlalchemy.sql import Select

from moneta.cursors import Mark
from moneta.models import Account, CashbackEntry, ImportRow, Statement, Txn
from moneta.schemas.statements import (
    DebitView,
    StatementDetail,
    StatementLine,
    StatementStatus,
    StatementView,
)


@dataclass(frozen=True)
class StatementQuery:
    """The filters of the list. The year is the one of the statement date."""

    account_id: UUID | None = None
    year: int | None = None


@dataclass(frozen=True)
class _Cover:
    """The registered and the waiting lines of one statement."""

    lines: Sequence[Txn]
    waiting: Sequence[int]


def statement_page(
    db: DbSession, chosen: StatementQuery, after: Mark | None, limit: int
) -> tuple[list[StatementView], Mark | None]:
    """Return one page of statements, newest first, then by id.

    Returns:
        The page, and the place the next page starts after.
    """
    stmt = _filtered(chosen).order_by(Statement.statement_date.desc(), Statement.id.desc())
    if after is not None:
        place = tuple_(Statement.statement_date, Statement.id)
        stmt = stmt.where(place < tuple_(after.day, after.id))
    window = db.scalars(stmt.limit(limit + 1)).all()
    page = window[:limit]
    nxt = None if len(window) <= limit else Mark(page[-1].statement_date, page[-1].id)
    return [_view(db, row, _cover(db, row)) for row in page], nxt


def statement_detail(db: DbSession, statement_id: UUID) -> StatementDetail | None:
    """Read one statement with its lines and its debit.

    Returns:
        The document, or None when there is no such statement.
    """
    row = db.get(Statement, statement_id)
    if row is None:
        return None
    cover = _cover(db, row)
    back = _cashback(db, cover.lines)
    summary = _view(db, row, cover)
    return StatementDetail(
        **dict(summary),
        lines=[_line(txn, back.get(txn.id)) for txn in cover.lines],
        debit=_debit(db, row.settlement_txn_id),
    )


def _filtered(chosen: StatementQuery) -> Select[Statement]:
    """Apply the filters.

    Returns:
        The query.
    """
    stmt = select(Statement)
    if chosen.account_id is not None:
        stmt = stmt.where(Statement.account_id == chosen.account_id)
    if chosen.year is not None:
        first, last = date(chosen.year, 1, 1), date(chosen.year, 12, 31)
        stmt = stmt.where(Statement.statement_date.between(first, last))
    return stmt


def _cover(db: DbSession, row: Statement) -> _Cover:
    """Read the lines of the statement's file.

    A line that another import had registered first counts, although it names no statement.

    Returns:
        The registered lines by day, and the amounts that wait in the inbox.
    """
    stmt = select(Txn).where(_printed(row)).order_by(Txn.value_date, Txn.id)
    waiting = select(ImportRow).where(
        ImportRow.batch_id == row.batch_id, ImportRow.status == "pending"
    )
    amounts = [item.parsed.get("amount_minor") for item in db.scalars(waiting)]
    return _Cover(db.scalars(stmt).all(), [item for item in amounts if isinstance(item, int)])


def _printed(row: Statement) -> ColumnElement[bool]:
    """Match the registered lines that the file of a statement prints.

    Returns:
        The condition, on `txn`.
    """
    known = select(ImportRow.duplicate_of_txn_id).where(
        ImportRow.batch_id == row.batch_id,
        ImportRow.status == "skipped",
        ImportRow.duplicate_of_txn_id.is_not(None),
    )
    return or_(Txn.statement_id == row.id, Txn.id.in_(known))


def _view(db: DbSession, row: Statement, cover: _Cover) -> StatementView:
    """Put a statement and its cover together.

    Returns:
        The document.
    """
    amounts = [txn.amount_minor for txn in cover.lines]
    debit_difference_minor = _debit_difference(db, row)
    lines_minor = sum(amount for amount in amounts if amount < 0)
    lines_difference_minor = sum(amounts) - row.purchases_minor - row.payments_minor
    line_count = len(amounts)
    pending_count = len(cover.waiting)
    pending_minor = sum(cover.waiting)
    paid = debit_difference_minor is not None
    return StatementView(
        id=str(row.id),
        account_id=str(row.account_id),
        account_name=db.get_one(Account, row.account_id).name,
        batch_id=None if row.batch_id is None else str(row.batch_id),
        period_start=row.period_start,
        period_end=row.period_end,
        statement_date=row.statement_date,
        due_date=row.due_date,
        previous_balance_minor=row.previous_balance_minor,
        purchases_minor=row.purchases_minor,
        payments_minor=row.payments_minor,
        new_balance_minor=row.new_balance_minor,
        amount_debited_minor=row.amount_debited_minor,
        cashback_reported_minor=row.cashback_reported_minor,
        settlement_txn_id=str(row.settlement_txn_id) if paid else None,
        status=_status(debit_difference_minor, lines_difference_minor, pending_count),
        debit_difference_minor=debit_difference_minor,
        lines_minor=lines_minor,
        lines_difference_minor=lines_difference_minor,
        line_count=line_count,
        pending_count=pending_count,
        pending_minor=pending_minor,
    )


def _debit_difference(db: DbSession, row: Statement) -> int | None:
    """Compare the debit with the amount the statement prints.

    Returns:
        The difference, or None without a debit.
    """
    if row.settlement_txn_id is None:
        return None
    return abs(db.get_one(Txn, row.settlement_txn_id).amount_minor) - row.amount_debited_minor


def _status(difference: int | None, missing: int, waiting: int) -> StatementStatus:
    """Name the first thing that is still open.

    Returns:
        The status.
    """
    if difference is None:
        return "missing_debit"
    if difference != 0:
        return "debit_mismatch"
    return "lines_missing" if missing or waiting else "reconciled"


def _cashback(db: DbSession, lines: Sequence[Txn]) -> dict[UUID, int]:
    """Add the recorded cashback of each line.

    Returns:
        The amounts, by line.
    """
    stmt = select(CashbackEntry).where(CashbackEntry.txn_id.in_([txn.id for txn in lines]))
    found: dict[UUID, int] = {}
    for entry in db.scalars(stmt):
        if entry.txn_id is not None:
            found[entry.txn_id] = found.get(entry.txn_id, 0) + entry.cashback_minor
    return found


def _line(txn: Txn, back: int | None) -> StatementLine:
    """Copy the public fields of a line.

    Returns:
        The document.
    """
    return StatementLine(
        txn_id=str(txn.id),
        booking_date=txn.booking_date,
        value_date=txn.value_date,
        description=txn.description_raw,
        merchant_key=txn.merchant_key,
        amount_minor=txn.amount_minor,
        cashback_minor=back,
    )


def _debit(db: DbSession, txn_id: UUID | None) -> DebitView | None:
    """Read the bank line of a settlement.

    Returns:
        The document, or None without a debit.
    """
    if txn_id is None:
        return None
    txn = db.get_one(Txn, txn_id)
    return DebitView(
        txn_id=str(txn.id),
        account_id=str(txn.account_id),
        account_name=db.get_one(Account, txn.account_id).name,
        value_date=txn.value_date,
        merchant_key=txn.merchant_key,
        amount_minor=txn.amount_minor,
    )
