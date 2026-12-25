"""A fee finds its purchase in a file of several years. Synthetic rows only."""

from datetime import date
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select

from import_support import _household
from json_support import nested
from moneta.models import Txn
from pipeline_support import Line, confirm, merchant, proposal, session, staged

_EARLY = date(2023, 1, 10)
_LATE = date(2025, 1, 10)
_MANY = 205


def test_an_early_fee_keeps_its_purchase(account: tuple[TestClient, str]) -> None:
    """Many purchases around a later fee do not push out the purchase of an early one."""
    with _household(account) as (client, _name, account_id):
        bought = Line(_EARLY, f"COMPRA {merchant()}", -1000, "11,00USD")
        later = Line(_LATE, f"COMPRA {merchant()}", -333)
        for row in staged(client, account_id, [bought, later]):
            status, text = confirm(client, row)
            assert status == 200, text
        _repeat(later.day, -333)
        fees = [Line(day, "TAXA DE CONVERSAO", -10) for day in (_EARLY, _LATE)]
        early, _late = staged(client, account_id, fees)
        assert nested(proposal(early)["link"])["type"] == "fx_fee"


def _repeat(day: date, amount: int) -> None:
    """Register many more copies of one purchase, as a long history would."""
    with session() as db:
        stmt = select(Txn).where(Txn.value_date == day, Txn.amount_minor == amount)
        found = db.scalars(stmt).one()
        kept = {
            column.key: getattr(found, column.key)
            for column in Txn.__table__.columns
            if column.key not in ("id", "fingerprint")
        }
        db.add_all(Txn(**kept, fingerprint=uuid4().bytes * 2) for _ in range(_MANY))
        db.commit()
