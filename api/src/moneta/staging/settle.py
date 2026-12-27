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
        if statement is not None:
            _pay(db, row, statement)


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


def _pay(db: DbSession, row: ImportRow, statement: Statement) -> None:
    """Point the statement at the debit, and learn the debit name of its card."""
    amount = row.parsed.get("amount_minor")
    statement.settlement_txn_id = row.txn_id
    statement.reconciled = isinstance(amount, int) and abs(amount) == statement.amount_debited_minor
    card = db.get_one(Account, statement.account_id)
    name = row.parsed.get("merchant_key")
    if statement.reconciled and card.settlement_merchant_key is None and isinstance(name, str):
        card.settlement_merchant_key = name
