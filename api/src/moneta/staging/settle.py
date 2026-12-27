"""Point a card statement at the bank debit that a person confirmed for it."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import Select, Text, func, select
from sqlalchemy.orm import Session as DbSession

from moneta.models import Account, ImportRow, Statement
from moneta.reading import uuid_of

_CATEGORY = "cartao_credito"


def settled_by(row_ids: Sequence[UUID]) -> Select[str | None]:
    """Select the statements that the proposals of these rows would settle.

    Returns:
        The query of their ids, as text.
    """
    named = func.jsonb_extract_path_text(ImportRow.proposal, "link", "statement_id", type_=Text)
    return select(named).where(ImportRow.id.in_(row_ids))


def settle(db: DbSession, rows: Sequence[ImportRow]) -> None:
    """Record the debit of each statement whose proposed settlement was confirmed.

    A row that a person gave another category settles nothing. The first confirmed debit
    of exactly the statement's amount also gives the card its debit name.

    Args:
        db: The session that registered the rows. It holds the batches of the statements and
            the accounts of cards without a debit name.
        rows: The confirmed rows.
    """
    for row in rows:
        statement = _proposed(db, row)
        amount = row.parsed.get("amount_minor")
        if statement is not None and row.txn_id is not None and isinstance(amount, int):
            pay(db, statement, row.txn_id, amount, row.parsed.get("merchant_key"))


def _proposed(db: DbSession, row: ImportRow) -> Statement | None:
    """Return the open statement that a confirmed row says it pays.

    Returns:
        The statement, or None.
    """
    link = (row.proposal or {}).get("link")
    if not isinstance(link, dict) or row.txn_id is None or not _is_payment(row):
        return None
    found = uuid_of(link.get("statement_id"))
    if found is None:
        return None
    statement = db.get(Statement, found, populate_existing=True)
    return statement if statement is not None and statement.settlement_txn_id is None else None


def _is_payment(row: ImportRow) -> bool:
    """Return whether every part of the row is still a card payment.

    Returns:
        True when it is.
    """
    parts = (row.proposal or {}).get("allocations")
    if not isinstance(parts, list):
        return False
    return all(isinstance(part, dict) and part.get("category_code") == _CATEGORY for part in parts)


def pay(db: DbSession, statement: Statement, txn_id: UUID, amount: int, merchant: object) -> None:
    """Point the statement at a debit, and learn the debit name of its card.

    Only an exact amount reconciles the statement and names the card.

    Args:
        db: The session. It holds the batch of the statement, the debit, and the account of a
            card without a debit name.
        statement: The statement.
        txn_id: The debit.
        amount: The amount of the debit, in minor units.
        merchant: The merchant key of the debit.
    """
    statement.settlement_txn_id = txn_id
    statement.reconciled = abs(amount) == statement.amount_debited_minor
    card = db.get_one(Account, statement.account_id)
    unnamed = statement.reconciled and card.settlement_merchant_key is None
    if unnamed and isinstance(merchant, str):
        card.settlement_merchant_key = merchant
