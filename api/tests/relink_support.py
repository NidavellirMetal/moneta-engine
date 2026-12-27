"""Debits that are already registered, and the settlement of a statement. Synthetic only."""

from datetime import UTC, date, datetime
from uuid import uuid4

from sqlalchemy import select

from moneta.models import Allocation, AppUser, Category, Scope, Statement, Txn
from pipeline_support import session

DEBIT = "DD CETELEM-000123456"


def migrated_debit(
    account_id: str, day: date, cents: int, *, category: str = "cartao_credito"
) -> str:
    """Register a bank debit as the workbook migration does, without an inbox row.

    Returns:
        Its id.
    """
    now = datetime.now(UTC)
    with session() as db:
        txn = Txn(
            account_id=account_id,
            booking_date=day,
            value_date=day,
            description_raw=DEBIT,
            description_norm=DEBIT,
            merchant_key="CETELEM",
            txn_type="direct_debit",
            amount_minor=-cents,
            currency="EUR",
            fingerprint=uuid4().bytes,
            occurrence=0,
            legacy=True,
            confirmed_by=db.scalars(select(AppUser.id).limit(1)).one(),
            confirmed_at=now,
            updated_at=now,
        )
        db.add(txn)
        db.flush()
        db.add(
            Allocation(
                txn_id=txn.id,
                position=0,
                amount_minor=-cents,
                scope_id=db.scalars(select(Scope.id).limit(1)).one(),
                category_id=db.scalars(select(Category.id).where(Category.code == category)).one(),
                source="legacy",
            )
        )
        db.commit()
        return str(txn.id)


def settlement_of(card_id: str) -> tuple[str | None, bool]:
    """Read the settlement of the card's statement.

    Returns:
        The debit, and whether its amount matches.
    """
    with session() as db:
        found = db.scalars(select(Statement).where(Statement.account_id == card_id)).one()
        debit = found.settlement_txn_id
        return None if debit is None else str(debit), found.reconciled
