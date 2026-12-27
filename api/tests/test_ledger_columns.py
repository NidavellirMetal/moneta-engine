"""The list carries what a table shows, its totals, and bulk edit can add tags."""

from collections.abc import Iterator
from contextlib import contextmanager

from fastapi.testclient import TestClient
from sqlalchemy import Engine, event

from json_support import document, documents
from ledger_support import bulk, call, cash_body, code_of, make_tag, part, put_parts
from list_support import cash_account, entry, fetched

_TXNS = "/api/v1/transactions"


@contextmanager
def _statements() -> Iterator[list[str]]:
    """Record the SQL the block runs.

    Yields:
        The statements.
    """
    seen: list[str] = []

    def note(_conn: object, _cursor: object, statement: str, *_rest: object) -> None:
        seen.append(statement)

    event.listen(Engine, "before_cursor_execute", note)
    try:
        yield seen
    finally:
        event.remove(Engine, "before_cursor_execute", note)


def test_an_item_names_its_parts_its_links_and_who_confirmed(
    account: tuple[TestClient, str],
) -> None:
    """Scope, category, subcategory, tags, and source arrive with the list."""
    with cash_account(account) as (client, account_id):
        txn_id, tag_id = _refunded(client, account_id)
        item = fetched(client, _TXNS, account_ids=account_id)[0][0]
        named = (item["id"], item["description"], item["linked"])
        assert named == (txn_id, "COMPRA LOJA CASA", True)
        assert item["confirmed_by"]
        parts = documents(item["allocations"])
        _assert_parts(parts, tag_id)
        _status, text = call(client, "GET", f"{_TXNS}/{txn_id}")
        detail = document(text)
        assert (documents(detail["allocations"]), detail["linked"]) == (parts, True)


def _refunded(client: TestClient, account_id: str) -> tuple[str, str]:
    """Register a two-part line, one part tagged, and link an older line to it.

    Returns:
        The line id and the tag id.
    """
    name, tag_id = make_tag(client)
    body = cash_body(account_id, -300)
    body["allocations"] = [part(-100) | {"tags": [name]}, part(-200)]
    status, text = call(client, "POST", _TXNS, body)
    assert status == 201, text
    txn_id = str(document(text)["id"])
    other = entry(client, account_id, "2023-01-01", -50)
    link = {"to_txn_id": other, "link_type": "refund"}
    status, text = call(client, "POST", f"{_TXNS}/{txn_id}/links", link)
    assert status == 201, text
    return txn_id, tag_id


def _assert_parts(parts: list[dict[str, object]], tag_id: str) -> None:
    """Both parts are there in order, each with its labels and source."""
    assert [(row["amount_minor"], row["tags"]) for row in parts] == [(-100, [tag_id]), (-200, [])]
    for row in parts:
        empty = (row["subcategory_id"], row["beneficiary_id"])
        assert (row["source"], empty) == ("manual", (None, None))
        assert all((row["scope_id"], row["category_id"]))


def test_the_list_reads_no_more_for_a_longer_page(account: tuple[TestClient, str]) -> None:
    """One line and five lines cost the same number of statements."""
    with cash_account(account) as (client, account_id):
        for day in range(1, 6):
            entry(client, account_id, f"2024-02-0{day}")
        counts = []
        for size in (1, 5):
            with _statements() as seen:
                assert len(fetched(client, _TXNS, account_ids=account_id, limit=size)[0]) == size
            counts.append(len(seen))
        assert counts[0] == counts[1]


def test_the_list_counts_and_totals_what_the_filter_matches(
    account: tuple[TestClient, str],
) -> None:
    """Every page of one filter names the same count and total."""
    with cash_account(account) as (client, account_id):
        for day, amount in (("2024-02-01", -100), ("2024-02-02", -250), ("2024-03-01", -900)):
            entry(client, account_id, day, amount)
        params = {"account_ids": account_id, "to": "2024-02-28", "limit": 1}
        _status, text = call(client, "GET", _TXNS, params=params)
        first = document(text)
        assert (first["count"], first["total_minor"]) == (2, -350)
        _status, text = call(client, "GET", _TXNS, params=params | {"cursor": first["next_cursor"]})
        second = document(text)
        assert (second["count"], second["total_minor"]) == (2, -350)
        _status, text = call(client, "GET", _TXNS, params={"account_ids": account_id, "q": "zz"})
        assert (document(text)["count"], document(text)["total_minor"]) == (0, 0)


def test_bulk_edit_adds_tags_without_dropping_any(account: tuple[TestClient, str]) -> None:
    """`add_tags` keeps the tags a part has, and cannot come with `tags`."""
    with cash_account(account) as (client, account_id):
        first, first_id = make_tag(client)
        second, second_id = make_tag(client)
        txn_id = entry(client, account_id, "2024-02-01")
        status, text = put_parts(client, txn_id, [part(-100) | {"tags": [first]}])
        assert status == 200, text
        status, text = bulk(client, {"ids": [txn_id], "add_tags": [second, first, second]})
        assert status == 200, text
        parts = documents(fetched(client, _TXNS, account_ids=account_id)[0][0]["allocations"])
        assert sorted(str(tag) for tag in _tags(parts[0])) == sorted([first_id, second_id])
        status, text = bulk(client, {"ids": [txn_id], "add_tags": ["no_such_tag"]})
        assert (status, code_of(text)) == (422, "invalid_body")
        status, text = bulk(client, {"ids": [txn_id], "add_tags": [first], "tags": [first]})
        assert (status, code_of(text)) == (422, "invalid_body")


def _tags(row: dict[str, object]) -> list[object]:
    """The tag ids of a part."""
    raw = row["tags"]
    assert isinstance(raw, list)
    return list(raw)
