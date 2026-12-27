"""Two equal cash purchases on one day, and tags with spaces and accents."""

from uuid import uuid4

from fastapi.testclient import TestClient

from json_support import document, documents
from ledger_support import call, cash_body, code_of
from report_support import kept

_PATH = "/api/v1/transactions"


def test_an_equal_line_needs_a_second_yes(account: tuple[TestClient, str]) -> None:
    """A form sent twice registers one line. Two coffees are registered on purpose."""
    with kept(account) as (client, _username, _checking, cash):
        body = cash_body(cash, -150)
        assert call(client, "POST", _PATH, body)[0] == 201
        status, text = call(client, "POST", _PATH, body)
        assert (status, code_of(text)) == (409, "duplicate_line")
        for _again in range(2):
            status, text = call(client, "POST", _PATH, {**body, "allow_duplicate": True})
            assert status == 201, text
        page = document(client.get(f"{_PATH}?account_id={cash}").text)
        assert len(documents(page["items"])) == 3


def test_a_part_takes_a_tag_by_its_name(account: tuple[TestClient, str]) -> None:
    """The name of a trip has spaces and accents, and its case does not matter."""
    with kept(account) as (client, _username, _checking, cash):
        name = f"Férias {uuid4().hex[:8]}"
        status, tag = call(client, "POST", "/api/v1/tags", {"name": name, "kind": "trip"})
        assert status == 201, tag
        body = cash_body(cash, -150)
        parts = documents(body["allocations"])
        body["allocations"] = [{**parts[0], "tags": [name, name.upper()]}]
        status, text = call(client, "POST", _PATH, body)
        assert status == 201, text
        assert documents(document(text)["allocations"])[0]["tags"] == [document(tag)["id"]]
