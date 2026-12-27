"""A person sets or removes the debit of a card statement. The debit is not relabelled."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from moneta.locks import lock_account, lock_batches, lock_txns
from moneta.models import Account, AuditLog, Statement, Txn
from moneta.staging.settle import pay


def set_debit(db: DbSession, statement_id: UUID, txn_id: UUID, user_id: UUID) -> str | None:
    """Point a statement at a bank line that a person chose.

    Args:
        db: The session. The caller commits.
        statement_id: The statement.
        txn_id: The bank line.
        user_id: The person.

    Returns:
        None, or `not_found`, `invalid_body` for a line that is not money out of a bank
        account, or `conflict` for a line that pays another statement.
    """
    statement = _locked(db, statement_id)
    debit = lock_txns(db, [txn_id]).get(txn_id)
    if statement is None or debit is None:
        return "not_found"
    refused = _refusal(db, statement, debit)
    if refused is not None:
        return refused
    pay(db, statement, debit.id, debit.amount_minor, debit.merchant_key)
    _record(db, statement.id, user_id, "settle", debit.id)
    return None


def unset_debit(db: DbSession, statement_id: UUID, user_id: UUID) -> str | None:
    """Remove the debit of a statement. The removed debit is not linked again by itself.

    Args:
        db: The session. The caller commits.
        statement_id: The statement.
        user_id: The person.

    Returns:
        None, or `not_found`.
    """
    statement = _locked(db, statement_id)
    if statement is None:
        return "not_found"
    removed = statement.settlement_txn_id
    if removed is not None:
        statement.settlement_txn_id = None
        statement.reconciled = False
        _record(db, statement.id, user_id, "unsettle", removed)
    return None


def _locked(db: DbSession, statement_id: UUID) -> Statement | None:
    """Lock what owns a statement, and read it again.

    The card is locked while it has no debit name, because a debit may give it one.

    Returns:
        The statement, or None.
    """
    found = db.get(Statement, statement_id)
    if found is None:
        return None
    if db.get_one(Account, found.account_id).settlement_merchant_key is None:
        lock_account(db, found.account_id)
    if found.batch_id is not None:
        lock_batches(db, {found.batch_id})
    return db.get(Statement, statement_id, populate_existing=True)


def _refusal(db: DbSession, statement: Statement, debit: Txn) -> str | None:
    """Check that the line can pay this statement.

    Returns:
        The error code, or None.
    """
    if debit.amount_minor >= 0 or db.get_one(Account, debit.account_id).kind != "checking":
        return "invalid_body"
    other = select(Statement.id).where(
        Statement.settlement_txn_id == debit.id, Statement.id != statement.id
    )
    return None if db.scalars(other).first() is None else "conflict"


def _record(db: DbSession, statement_id: UUID, user_id: UUID, action: str, txn_id: UUID) -> None:
    """Record the decision. The relink job reads the removals."""
    db.add(
        AuditLog(
            user_id=user_id,
            entity="statement",
            entity_id=statement_id,
            action=action,
            diff={"txn_id": str(txn_id)},
        )
    )
