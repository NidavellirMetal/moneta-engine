"""A person sets and removes the debit of a statement. Synthetic rows only."""

from datetime import date
from uuid import uuid4

from fastapi.testclient import TestClient

from json_support import document, nested
from ledger_support import call
from refresh_support import refreshed
from relink_support import migrated_debit, settlement_of
from statement_support import card_file, card_household, earlier_statement, uploaded

_BOUGHT = ("06/01/2024", "COMPRA NO PERIODO", "-", "10,00", "110,00")
_JOB = "recompute_links"


def test_a_person_sets_the_debit_and_removes_it(account: tuple[TestClient, str]) -> None:
    """A debit that a person removed is not put back."""
    with card_household(account) as (client, checking, card):
        debit = migrated_debit(checking, date(2024, 2, 19), 3000)
        uploaded(client, card, card_file(_BOUGHT))
        path = f"/api/v1/statements/{_statement(client, card)}/settlement"
        status, text = call(client, "PUT", path, {"txn_id": debit})
        assert status == 200, text
        assert nested(document(text)["debit"])["txn_id"] == debit
        assert settlement_of(card) == (debit, True)
        assert call(client, "DELETE", path)[0] == 204
        assert call(client, "DELETE", path)[0] == 204
        refreshed(_JOB)
        assert settlement_of(card) == (None, False)


def test_a_debit_pays_one_statement_and_is_money_out_of_a_bank_account(
    account: tuple[TestClient, str],
) -> None:
    """Refusals change nothing."""
    with card_household(account) as (client, checking, card):
        uploaded(client, card, card_file(_BOUGHT))
        current = _statement(client, card)
        earlier = earlier_statement(card)
        debit = migrated_debit(checking, date(2024, 2, 19), 100)
        on_card = migrated_debit(card, date(2024, 2, 19), 3000)
        first = f"/api/v1/statements/{earlier}/settlement"
        second = f"/api/v1/statements/{current}/settlement"
        assert call(client, "PUT", first, {"txn_id": debit})[0] == 200
        status, text = call(client, "PUT", second, {"txn_id": debit})
        assert (status, document(text)["code"]) == (409, "conflict")
        assert call(client, "PUT", second, {"txn_id": on_card})[0] == 422
        assert call(client, "PUT", second, {"txn_id": str(uuid4())})[0] == 404
        gone = f"/api/v1/statements/{uuid4()}/settlement"
        assert call(client, "PUT", gone, {"txn_id": debit})[0] == 404
        assert call(client, "DELETE", gone)[0] == 404


def test_changing_a_debit_requires_a_session(account: tuple[TestClient, str]) -> None:
    """The debit routes are not public."""
    client, _username = account
    path = f"/api/v1/statements/{uuid4()}/settlement"
    statuses = [client.put(path, json={"txn_id": str(uuid4())}), client.delete(path)]
    assert [item.status_code for item in statuses] == [401, 401]


def _statement(client: TestClient, card_id: str) -> str:
    """Read the id of the card's only statement.

    Returns:
        The id.
    """
    status, text = call(client, "GET", f"/api/v1/statements?account_id={card_id}&year=2024")
    assert status == 200, text
    items = document(text)["items"]
    assert isinstance(items, list)
    return str(nested(items[0])["id"])
