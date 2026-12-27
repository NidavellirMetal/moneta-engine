"""Lists of lines go newest first, and a cursor holds the place in that order."""

import base64
import json
from datetime import date
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

from auth_support import database
from json_support import document, documents
from ledger_support import call, code_of
from list_support import cash_account, entry, every_page, fetched, ledger, staged
from moneta.cursors import BadCursor, Cursors
from moneta.ledger.query import list_txns
from moneta.rules import scan_rows

_TXNS = "/api/v1/transactions"
_ROWS = "/api/v1/staging/rows"


def _expected(made: dict[str, str]) -> list[str]:
    """Order ids by their day, then by id, both descending.

    Returns:
        The ids.
    """
    return sorted(made, key=lambda row_id: (made[row_id], UUID(row_id)), reverse=True)


def test_transactions_are_newest_first_and_ties_are_paged_once(
    account: tuple[TestClient, str],
) -> None:
    """Three lines share a day, and each is seen once."""
    with cash_account(account) as (client, account_id):
        days = ["2024-03-02", "2024-03-05", "2024-03-05", "2024-03-05", "2024-01-09"]
        made = {entry(client, account_id, day): day for day in days}
        seen = every_page(client, _TXNS, account_ids=account_id, limit=2)
        assert [item["id"] for item in seen] == _expected(made)


@settings(max_examples=25, deadline=None)
@given(
    before=st.lists(st.integers(0, 3), min_size=1, max_size=6),
    during=st.lists(st.integers(-1, 4), min_size=1, max_size=5),
    size=st.integers(1, 3),
)
def test_paging_while_lines_arrive_never_repeats_and_never_skips(
    before: list[int], during: list[int], size: int
) -> None:
    """A line that was there from the start is seen exactly once."""
    with ledger() as book:
        old = [book.add(number) for number in before]
        cursors = Cursors.of("s" * 32, "transactions", book.chosen)
        seen: list[UUID] = []
        waiting = list(during)
        cursor: str | None = None
        while True:
            with database() as db:
                rows, mark = list_txns(db, book.chosen, cursors.read(cursor), size)
                seen += [row.id for row in rows]
            if waiting:
                book.add(waiting.pop())
            if mark is None:
                break
            cursor = cursors.write(mark)
        assert len(seen) == len(set(seen))
        assert set(old) <= set(seen)


def test_a_signed_body_of_another_shape_is_refused() -> None:
    """A cursor an older release signed with other fields is not read."""
    cursors = Cursors.of("s" * 32, "transactions", None)
    body = base64.urlsafe_b64encode(b'{"old": 1}').decode().rstrip("=")
    with pytest.raises(BadCursor):
        cursors.read(f"{body}.{cursors._signature(body)}")


def test_the_inbox_is_newest_first_and_rows_without_a_date_come_first(
    account: tuple[TestClient, str],
) -> None:
    """A null date sorts above every date, and pages cross it without loss."""
    with cash_account(account) as (client, account_id):
        days = [date(2024, 2, 1), None, date(2024, 4, 1), None, date(2024, 4, 1)]
        ids = staged(account_id, days)
        for size in (1, 2, 3):
            seen = every_page(client, _ROWS, account_ids=account_id, limit=size, status="pending")
            found = [str(item["id"]) for item in seen]
            assert set(found[:2]) == {ids[1], ids[3]}
            assert found[:2] == sorted(found[:2], key=UUID, reverse=True)
            assert found[2:4] == sorted([ids[2], ids[4]], key=UUID, reverse=True)
            assert found[4:] == [ids[0]]


def _refused(client: TestClient, path: str, **params: object) -> None:
    """The request is refused for its cursor."""
    status, text = call(client, "GET", path, params=params)
    assert (status, code_of(text)) == (422, "invalid_cursor"), text


def test_a_cursor_of_another_list_filter_or_maker_is_refused(
    account: tuple[TestClient, str],
) -> None:
    """An old bare id, an edited place, another filter, and another list."""
    with cash_account(account) as (client, account_id):
        for day in ("2024-03-02", "2024-03-03"):
            entry(client, account_id, day)
        staged(account_id, [date(2024, 1, 1), date(2024, 1, 2)])
        _items, cursor = fetched(client, _TXNS, account_ids=account_id, limit=1)
        _rows, inbox = fetched(client, _ROWS, account_ids=account_id, limit=1)
        assert cursor is not None
        assert inbox is not None
        body, mac = cursor.split(".")
        place = document(base64.urlsafe_b64decode(body + "==").decode())
        place["i"] = str(uuid4())
        forged = base64.urlsafe_b64encode(json.dumps(place).encode()).decode().rstrip("=")
        for bad in (str(uuid4()), "nope", f"{forged}.{mac}", f"{body}.AAAA", inbox, "é.é"):
            _refused(client, _TXNS, account_ids=account_id, cursor=bad)
        _refused(client, _TXNS, cursor=cursor)
        _refused(client, _TXNS, account_ids=account_id, q="other", cursor=cursor)
        _refused(client, _ROWS, account_ids=account_id, cursor=cursor)
        _refused(client, _ROWS, account_ids=account_id, status="skipped", cursor=inbox)
        assert len(fetched(client, _TXNS, account_ids=account_id, limit=5, cursor=cursor)[0]) == 1


def test_a_rule_test_reads_the_newest_lines_and_pages_them(
    account: tuple[TestClient, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Past the cap the oldest lines are the ones left out."""
    with cash_account(account) as (client, account_id):
        days = ["2024-03-01", "2024-03-03", "2024-03-02", "2024-03-04"]
        made = {day: entry(client, account_id, day) for day in days}
        monkeypatch.setattr(scan_rows, "_CAP", 3)
        with database() as db:
            rows, truncated = scan_rows.load_rows(db, None, [UUID(account_id)])
            assert truncated
            assert [str(row.value_date) for row in rows] == sorted(days, reverse=True)[:3]
        _assert_paged(client, account_id, made)


def _assert_paged(client: TestClient, account_id: str, made: dict[str, str]) -> None:
    """The sample pages newest first under the cap, and its cursor belongs to one draft."""
    body: dict[str, object] = {
        "match": {"all": [{"field": "description", "op": "contains", "value": "compra"}]},
        "action": {"type": "classify", "category_code": "varias", "scope_code": "joint"},
        "period": "all",
        "account_ids": [account_id],
        "limit": 2,
    }
    status, text = call(client, "POST", "/api/v1/rules:test", body)
    assert status == 200, text
    first = document(text)
    cursor = first["next_cursor"]
    _status, text = call(client, "POST", "/api/v1/rules:test", body | {"cursor": cursor})
    second = document(text)
    ids = [item["id"] for page in (first, second) for item in _sample(page)]
    assert ids == [made[day] for day in sorted(made, reverse=True)[:3]]
    assert second["next_cursor"] is None
    changed = body | {"period": "24m", "cursor": cursor}
    status, text = call(client, "POST", "/api/v1/rules:test", changed)
    assert (status, code_of(text)) == (422, "invalid_cursor")


def _sample(page: dict[str, object]) -> list[dict[str, object]]:
    """The sampled lines of a rule test answer."""
    return documents(page["sample"])
