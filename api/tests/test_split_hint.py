"""A merchant that is often split says so, and keeps one label. Synthetic rows only."""

from datetime import date, timedelta

from fastapi.testclient import TestClient

from import_support import _household
from json_support import document
from ledger_support import call
from pipeline_support import Line, confirm, merchant, parts, proposal, staged

_START = date(2024, 3, 1)


def test_a_merchant_split_in_three_of_ten_is_flagged(account: tuple[TestClient, str]) -> None:
    """Two splits in five lines: the usual single label is proposed, with the hint."""
    shop = merchant()
    with _household(account) as (client, _name, account_id):
        _confirmed(client, account_id, shop, splits=2, singles=3)
        (row,) = staged(client, account_id, [Line(date(2024, 5, 2), f"COMPRA {shop}", -900)])
        found = proposal(row)
        assert found["needs_split_hint"] is True
        assert found["source"] == "history"
        assert [part["category_code"] for part in parts(row)] == ["casa"]


def test_a_merchant_rarely_split_is_not_flagged(account: tuple[TestClient, str]) -> None:
    """One split in five lines is under the line."""
    shop = merchant()
    with _household(account) as (client, _name, account_id):
        _confirmed(client, account_id, shop, splits=1, singles=4)
        (row,) = staged(client, account_id, [Line(date(2024, 5, 2), f"COMPRA {shop}", -900)])
        assert proposal(row)["needs_split_hint"] is False


def _confirmed(
    client: TestClient, account_id: str, shop: str, *, splits: int, singles: int
) -> None:
    """Confirm purchases of one shop, some of them in two parts of changing size."""
    lines = [
        Line(_START + timedelta(weeks=week), f"COMPRA {shop}", -1000)
        for week in range(splits + singles)
    ]
    for index, row in enumerate(staged(client, account_id, lines)):
        if index < splits:
            _split(client, row, -100 * (index * 3 + 1))
        status, text = confirm(client, _read(client, row), category=None)
        assert status == 200, text


def _split(client: TestClient, row: dict[str, object], first: int) -> None:
    """Edit a row into two parts."""
    (whole,) = parts(row)
    edited: list[dict[str, object]] = [
        {**whole, "amount_minor": first, "category_code": "casa"},
        {**whole, "amount_minor": -1000 - first, "category_code": "varias"},
    ]
    status, text = call(
        client, "PATCH", f"/api/v1/staging/rows/{row['id']}", {"allocations": edited}
    )
    assert status == 200, text
    row.update(document(text))


def _read(client: TestClient, row: dict[str, object]) -> dict[str, object]:
    """Give a single line the usual category before it is confirmed.

    Returns:
        The row to confirm.
    """
    if len(parts(row)) == 1:
        (whole,) = parts(row)
        path = f"/api/v1/staging/rows/{row['id']}"
        body: dict[str, object] = {"allocations": [{**whole, "category_code": "casa"}]}
        status, text = call(client, "PATCH", path, body)
        assert status == 200, text
        return document(text)
    return row
