"""Read card statements with the lines and the debit that cover them."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from sqlalchemy import select, tuple_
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
    """The lines of one statement, the amounts that wait, its debit, and its account names."""

    lines: Sequence[Txn]
    waiting: Sequence[int]
    debit: Txn | None
    names: dict[UUID, str]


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
    covers = _covers(db, page)
    return [_view(row, covers[row.id]) for row in page], nxt


def statement_detail(db: DbSession, statement_id: UUID) -> StatementDetail | None:
    """Read one statement with its lines and its debit.

    Returns:
        The document, or None when there is no such statement.
    """
    row = db.get(Statement, statement_id)
    if row is None:
        return None
    cover = _covers(db, [row])[row.id]
    back = _cashback(db, cover.lines)
    return StatementDetail(
        **dict(_view(row, cover)),
        lines=[_line(txn, back.get(txn.id)) for txn in cover.lines],
        debit=_debit(cover),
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


def _covers(db: DbSession, rows: Sequence[Statement]) -> dict[UUID, _Cover]:
    """Read what covers these statements, with the same few queries for any number of them.

    Returns:
        The cover of each, by statement.
    """
    lines = _lines(db, rows)
    waiting = _waiting(db, rows)
    debits = _debits(db, rows)
    owners = {row.account_id for row in rows} | {txn.account_id for txn in debits.values()}
    named = db.scalars(select(Account).where(Account.id.in_(owners)))
    names = {account.id: account.name for account in named}
    return {
        row.id: _Cover(
            lines[row.id],
            waiting.get(row.batch_id, []),
            None if row.settlement_txn_id is None else debits[row.settlement_txn_id],
            names,
        )
        for row in rows
    }


def _lines(db: DbSession, rows: Sequence[Statement]) -> dict[UUID, list[Txn]]:
    """Read the registered lines that the file of each statement prints.

    A line that another import had registered first counts, although it names no statement.

    Returns:
        The lines of each statement, by day.
    """
    own = select(Txn).where(Txn.statement_id.in_([row.id for row in rows]))
    found: dict[UUID, dict[UUID, Txn]] = {row.id: {} for row in rows}
    for txn in db.scalars(own):
        if txn.statement_id is not None:
            found[txn.statement_id][txn.id] = txn
    known = _known(db, rows)
    for row in rows:
        found[row.id] |= known.get(row.batch_id, {})
    return {
        key: sorted(lines.values(), key=lambda txn: (txn.value_date, txn.id))
        for key, lines in found.items()
    }


def _known(db: DbSession, rows: Sequence[Statement]) -> dict[UUID | None, dict[UUID, Txn]]:
    """Read the lines that rows of these files were skipped as duplicates of.

    Returns:
        The lines of each batch, by id.
    """
    stmt = (
        select(ImportRow.batch_id, Txn)
        .join(Txn, Txn.id == ImportRow.duplicate_of_txn_id)
        .where(ImportRow.batch_id.in_(_batches(rows)), ImportRow.status == "skipped")
    )
    found: dict[UUID | None, dict[UUID, Txn]] = {}
    for batch_id, txn in db.execute(stmt):
        found.setdefault(batch_id, {})[txn.id] = txn
    return found


def _waiting(db: DbSession, rows: Sequence[Statement]) -> dict[UUID | None, list[int]]:
    """Read the amounts that wait in the inbox of each file.

    Returns:
        The amounts of each batch.
    """
    stmt = select(ImportRow).where(
        ImportRow.batch_id.in_(_batches(rows)), ImportRow.status == "pending"
    )
    found: dict[UUID | None, list[int]] = {}
    for item in db.scalars(stmt):
        amount = item.parsed.get("amount_minor")
        if isinstance(amount, int):
            found.setdefault(item.batch_id, []).append(amount)
    return found


def _batches(rows: Sequence[Statement]) -> list[UUID]:
    """Return the batches of the files of these statements."""
    return [row.batch_id for row in rows if row.batch_id is not None]


def _debits(db: DbSession, rows: Sequence[Statement]) -> dict[UUID, Txn]:
    """Read the bank lines that pay these statements.

    Returns:
        Them, by id.
    """
    paid = [row.settlement_txn_id for row in rows if row.settlement_txn_id is not None]
    return {txn.id: txn for txn in db.scalars(select(Txn).where(Txn.id.in_(paid)))}


def _view(row: Statement, cover: _Cover) -> StatementView:
    """Put a statement and its cover together.

    Returns:
        The document.
    """
    amounts = [txn.amount_minor for txn in cover.lines]
    debit_difference_minor = _debit_difference(row, cover.debit)
    lines_minor = sum(amount for amount in amounts if amount < 0)
    lines_difference_minor = sum(amounts) - row.purchases_minor - row.payments_minor
    line_count = len(amounts)
    pending_count = len(cover.waiting)
    pending_minor = sum(cover.waiting)
    paid = debit_difference_minor is not None
    return StatementView(
        id=str(row.id),
        account_id=str(row.account_id),
        account_name=cover.names[row.account_id],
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
        status=_status(
            _open_difference(row, debit_difference_minor), lines_difference_minor, pending_count
        ),
        debit_difference_minor=debit_difference_minor,
        lines_minor=lines_minor,
        lines_difference_minor=lines_difference_minor,
        line_count=line_count,
        pending_count=pending_count,
        pending_minor=pending_minor,
    )


def _debit_difference(row: Statement, debit: Txn | None) -> int | None:
    """Compare the debit with the amount the statement prints.

    Returns:
        The difference, or None without a debit.
    """
    return None if debit is None else abs(debit.amount_minor) - row.amount_debited_minor


def _open_difference(row: Statement, difference: int | None) -> int | None:
    """Treat a statement with nothing to debit as paid.

    Returns:
        The difference that the status reads.
    """
    return 0 if difference is None and row.amount_debited_minor == 0 else difference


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


def _debit(cover: _Cover) -> DebitView | None:
    """Copy the public fields of the bank line of a settlement.

    Returns:
        The document, or None without a debit.
    """
    txn = cover.debit
    if txn is None:
        return None
    return DebitView(
        txn_id=str(txn.id),
        account_id=str(txn.account_id),
        account_name=cover.names[txn.account_id],
        value_date=txn.value_date,
        merchant_key=txn.merchant_key,
        amount_minor=txn.amount_minor,
    )
