"""Cashback programmes and entries. Synthetic rows only."""

from datetime import date
from uuid import uuid4

from fastapi.testclient import TestClient

from cashback_support import programme_with_entries
from import_support import _household
from json_support import document, documents
from ledger_support import call
from pipeline_support import card_account

_PROGRAMS = "/api/v1/cashback/programs"
_ENTRIES = "/api/v1/cashback/entries"


def test_a_programme_is_listed_and_changed(account: tuple[TestClient, str]) -> None:
    """Only the fields a patch names change. A rate can be cleared."""
    with _household(account) as home, programme_with_entries() as (code, program_id):
        client = home[0]
        found = [item for item in _items(client, _PROGRAMS) if item["code"] == code]
        assert found == [_view(program_id, code, rate=300, account_id=None)]
        card = card_account(client)
        body: dict[str, object] = {"account_id": card, "default_rate_bp": None}
        status, text = call(client, "PATCH", f"{_PROGRAMS}/{program_id}", body)
        assert status == 200, text
        assert document(text) == _view(program_id, code, rate=None, account_id=card)


def test_a_patch_that_does_not_fit_is_refused(account: tuple[TestClient, str]) -> None:
    """A programme takes a card account, a rate up to 100%, and keeps a name."""
    with _household(account) as home, programme_with_entries() as (_code, program_id):
        client, _name, checking = home
        path = f"{_PROGRAMS}/{program_id}"
        bodies: list[dict[str, object]] = [
            {"account_id": checking},
            {"default_rate_bp": 10001},
            {"name": None},
        ]
        assert [call(client, "PATCH", path, body)[0] for body in bodies] == [422, 422, 422]
        assert call(client, "PATCH", f"{_PROGRAMS}/{uuid4()}", {"active": False})[0] == 404


def test_one_card_has_one_programme(account: tuple[TestClient, str]) -> None:
    """A second programme for the same card is refused."""
    with (
        _household(account) as home,
        programme_with_entries() as (_a, first),
        programme_with_entries() as (_b, second),
    ):
        client = home[0]
        card: dict[str, object] = {"account_id": card_account(client)}
        assert call(client, "PATCH", f"{_PROGRAMS}/{first}", card)[0] == 200
        status, text = call(client, "PATCH", f"{_PROGRAMS}/{second}", card)
        assert (status, document(text)["code"]) == (409, "conflict")


def test_entries_page_newest_first(account: tuple[TestClient, str]) -> None:
    """The filters are a programme and a year, and the cursor belongs to them."""
    with _household(account) as home, programme_with_entries() as (code, program_id):
        client = home[0]
        query = f"{_ENTRIES}?program={code}&year=2024&limit=1"
        first = _read(client, query)
        (newest,) = documents(first["items"])
        assert newest["entry_date"] == date(2024, 3, 1).isoformat()
        assert (newest["program_id"], newest["program_code"]) == (program_id, code)
        assert (newest["cashback_minor"], newest["source"]) == (30, "legacy")
        second = _read(client, f"{query}&cursor={first['next_cursor']}")
        (older,) = documents(second["items"])
        assert (older["entry_date"], second["next_cursor"]) == ("2024-02-01", None)
        other = f"{_ENTRIES}?program={code}&cursor={first['next_cursor']}"
        assert call(client, "GET", other)[0] == 422
        assert _items(client, f"{_ENTRIES}?statement_id={uuid4()}") == []


def test_the_cashback_routes_require_a_session(account: tuple[TestClient, str]) -> None:
    """Cashback is not public."""
    client, _username = account
    statuses = [
        client.get(_PROGRAMS),
        client.get(_ENTRIES),
        client.patch(f"{_PROGRAMS}/{uuid4()}", json={"active": True}),
    ]
    assert [item.status_code for item in statuses] == [401, 401, 401]


def _view(
    program_id: str, code: str, *, rate: int | None, account_id: str | None
) -> dict[str, object]:
    """The expected programme.

    Returns:
        The document.
    """
    return {
        "id": program_id,
        "code": code,
        "name": "Programa inventado",
        "active": True,
        "default_rate_bp": rate,
        "account_id": account_id,
    }


def _read(client: TestClient, path: str) -> dict[str, object]:
    """Read a document.

    Returns:
        It.
    """
    status, text = call(client, "GET", path)
    assert status == 200, text
    return document(text)


def _items(client: TestClient, path: str) -> list[dict[str, object]]:
    """Read one page.

    Returns:
        The items.
    """
    return documents(_read(client, path)["items"])
