"""Confirming writes the link that was proposed, in either order. Synthetic rows only."""

from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy import select

from import_support import _household
from json_support import document
from moneta.models import TxnLink
from pipeline_support import Line, confirm, merchant, session, staged


def test_a_fee_is_linked_to_the_purchase_it_is_confirmed_with(
    account: tuple[TestClient, str],
) -> None:
    """A group is confirmed together."""
    with _household(account) as (client, _name, account_id):
        lines = [
            Line(date(2024, 3, 30), f"COMPRA {merchant()}", -1000, "11,00USD"),
            Line(date(2024, 3, 30), "TAXA DE CONVERSAO", -10),
        ]
        bought, fee = staged(client, account_id, lines)
        status, text = confirm(client, bought, members=[fee])
        assert status == 200, text
        purchase, charged = _ids(text)
        assert _linked(charged) == [("fx_fee", purchase)]


def test_a_refund_confirmed_first_is_linked_when_its_purchase_is(
    account: tuple[TestClient, str],
) -> None:
    """The order of the two decisions does not matter."""
    shop = merchant()
    with _household(account) as (client, _name, account_id):
        lines = [
            Line(date(2024, 3, 1), f"COMPRA {shop}", -1000),
            Line(date(2024, 3, 8), f"DEV. COMPRA {shop}", 1000),
        ]
        bought, returned = staged(client, account_id, lines)
        status, text = confirm(client, returned)
        assert status == 200, text
        (refund,) = _ids(text)
        assert _linked(refund) == []
        status, text = confirm(client, bought)
        assert status == 200, text
        (purchase,) = _ids(text)
        assert _linked(refund) == [("refund", purchase)]


def _ids(text: str) -> list[str]:
    """Read the registered ids of a confirmation.

    Returns:
        Them.
    """
    found = document(text)["txn_ids"]
    assert isinstance(found, list)
    return [str(item) for item in found]


def _linked(txn_id: str) -> list[tuple[str, str]]:
    """Read the links that start at a line.

    Returns:
        The type and the other end of each.
    """
    with session() as db:
        stmt = select(TxnLink).where(TxnLink.from_txn_id == txn_id)
        return [(link.link_type, str(link.to_txn_id)) for link in db.scalars(stmt)]
