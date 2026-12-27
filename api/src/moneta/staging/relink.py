"""Settle statements and write links for lines that were confirmed before their other end.

A statement can arrive after its debit, a migrated debit has no inbox row, and two lines that
are confirmed at the same moment do not see each other. The job only adds what is missing.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from uuid import UUID

from sqlalchemy import ColumnElement, Text, cast, exists, func, select
from sqlalchemy.orm import Session as DbSession

from moneta.jobs.queue import enqueue
from moneta.locks import lock_account, lock_batches
from moneta.models import Account, Allocation, AuditLog, Category, ImportRow, Statement, Txn
from moneta.staging.links import write_links
from moneta.staging.settle import pay

_KIND = "recompute_links"
_CATEGORY = "cartao_credito"
_WINDOW = timedelta(days=5)


@dataclass(frozen=True)
class _Open:
    """A statement without a debit, and what its card is called on a bank line."""

    statement: Statement
    name: str | None
    due: date


def queue_relink(db: DbSession, batch_ids: Collection[UUID], now: datetime) -> None:
    """Queue the job of each batch, in one order.

    Args:
        db: The session of the change.
        batch_ids: The batches that gained a confirmed line or a statement.
        now: The current time.
    """
    for batch_id in sorted(batch_ids):
        enqueue(db, _KIND, {"batch_id": str(batch_id)}, now)


def relink(db: DbSession, batch_id: UUID) -> None:
    """Settle the open statements, and write the links of the confirmed rows of a batch.

    A debit or a link that already exists is never changed.

    Args:
        db: The session. The caller commits.
        batch_id: The batch that changed.
    """
    first = _matches(db)
    _lock(db, batch_id, first)
    stmt = select(ImportRow).where(ImportRow.batch_id == batch_id, ImportRow.status == "confirmed")
    held = write_links(db, db.scalars(stmt).all(), [debit.id for _, debit in first])
    _settle(db, {(item.statement.id, debit.id) for item, debit in first if debit.id in held})


def _lock(db: DbSession, batch_id: UUID, pairs: Sequence[tuple[_Open, Txn]]) -> None:
    """Lock the cards that may learn a name, then the batches that are written to."""
    cards = {item.statement.account_id for item, _ in pairs if item.name is None}
    for account_id in sorted(cards):
        lock_account(db, account_id)
    owners = {item.statement.batch_id for item, _ in pairs}
    lock_batches(db, {batch_id} | {owner for owner in owners if owner is not None})


def _settle(db: DbSession, seen: set[tuple[UUID, UUID]]) -> None:
    """Choose again under the locks, and keep only the pairs that were locked."""
    for item, debit in _matches(db):
        if (item.statement.id, debit.id) in seen:
            pay(db, item.statement, debit.id, debit.amount_minor, debit.merchant_key)


def _matches(db: DbSession) -> list[tuple[_Open, Txn]]:
    """Choose a registered debit for each open statement. A debit is chosen once.

    Returns:
        The pairs, by due date.
    """
    found: list[tuple[_Open, Txn]] = []
    taken: set[UUID] = set()
    for item in _open_statements(db):
        free = [debit for debit in _debits(db, item) if debit.id not in taken]
        chosen = _choose(item, free)
        if chosen is not None:
            taken.add(chosen.id)
            found.append((item, chosen))
    return found


def _open_statements(db: DbSession) -> list[_Open]:
    """Read the statements that have something due, a due date, and no debit.

    Returns:
        Them, by due date.
    """
    stmt = (
        select(Statement, Account.settlement_merchant_key)
        .join(Account, Account.id == Statement.account_id)
        .where(Statement.settlement_txn_id.is_(None), Statement.due_date.is_not(None))
        .where(Statement.amount_debited_minor != 0)
        .order_by(Statement.due_date, Statement.id)
        .execution_options(populate_existing=True)
    )
    return [
        _Open(statement, name, statement.due_date)
        for statement, name in db.execute(stmt)
        if statement.due_date is not None
    ]


def _debits(db: DbSession, item: _Open) -> Sequence[Txn]:
    """Read the registered card payments that may settle a statement.

    Returns:
        Them, earliest first.
    """
    stmt = (
        select(Txn)
        .join(Account, Account.id == Txn.account_id)
        .where(
            Account.kind == "checking",
            Txn.amount_minor < 0,
            Txn.value_date.between(item.due - _WINDOW, item.due + _WINDOW),
            _paid_to_the_card(),
            _free(item.statement.id),
        )
        .order_by(Txn.value_date, Txn.id)
        .execution_options(populate_existing=True)
    )
    if item.name is not None:
        stmt = stmt.where(Txn.merchant_key == item.name)
    return db.scalars(stmt).all()


def _paid_to_the_card() -> ColumnElement[bool]:
    """Match a line whose parts are all card payments.

    Returns:
        The condition, on `txn`.
    """
    parts = select(Allocation.id).join(Category, Category.id == Allocation.category_id)
    own = parts.where(Allocation.txn_id == Txn.id)
    card = exists(own.where(Category.code == _CATEGORY))
    return card & ~exists(own.where(Category.code != _CATEGORY))


def _free(statement_id: UUID) -> ColumnElement[bool]:
    """Match a line that settles nothing, and that no person took away from this statement.

    Returns:
        The condition, on `txn`.
    """
    settles = select(Statement.id).where(Statement.settlement_txn_id == Txn.id)
    undone = select(AuditLog.id).where(
        AuditLog.entity == "statement",
        AuditLog.entity_id == statement_id,
        AuditLog.action == "unsettle",
        func.jsonb_extract_path_text(AuditLog.diff, "txn_id", type_=Text) == cast(Txn.id, Text),
    )
    return ~exists(settles) & ~exists(undone)


def _choose(item: _Open, debits: Sequence[Txn]) -> Txn | None:
    """Choose the debit of the exact amount, closest to the due date.

    Without one, a card with a debit name takes its only debit of the window as a mismatch.

    Returns:
        The debit, or None.
    """
    amount = item.statement.amount_debited_minor
    exact = [debit for debit in debits if -debit.amount_minor == amount]
    if exact:
        return min(exact, key=lambda debit: abs((debit.value_date - item.due).days))
    if item.name is not None and len(debits) == 1:
        return debits[0]
    return None
