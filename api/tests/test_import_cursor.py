"""The import history takes a signed cursor, tied to the account filter."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import update

from auth_support import database
from import_support import _CSV, _EXTRA, _household, _object, _upload
from json_support import documents
from ledger_support import call, code_of
from list_support import every_page
from moneta.models import ImportBatch

_IMPORTS = "/api/v1/imports"


def test_uploads_of_one_instant_are_paged_once_each(account: tuple[TestClient, str]) -> None:
    """Equal times fall back to the id, newest first."""
    with _household(account) as (client, _username, created):
        files = [_CSV.encode(), _EXTRA.encode(), _CSV.replace("LOJA", "CAFE").encode()]
        ids = [str(_object(_upload(client, created, data)[1])["id"]) for data in files]
        _same_instant(created)
        seen = every_page(client, _IMPORTS, account_id=created, limit=1)
        assert [item["id"] for item in seen] == sorted(ids, key=UUID, reverse=True)


def test_a_cursor_of_another_filter_or_shape_is_refused(account: tuple[TestClient, str]) -> None:
    """A bare batch id, and the cursor of a list limited to one account."""
    with _household(account) as (client, _username, created):
        first = str(_object(_upload(client, created, _CSV.encode())[1])["id"])
        _upload(client, created, _EXTRA.encode())
        _status, text = call(client, "GET", _IMPORTS, params={"account_id": created, "limit": 1})
        cursor = str(_object(text)["next_cursor"])
        assert documents(_object(text)["items"])
        for params in (
            {"account_id": created, "cursor": first},
            {"account_id": created, "cursor": str(uuid4())},
            {"cursor": cursor},
            {"account_id": str(uuid4()), "cursor": cursor},
        ):
            status, text = call(client, "GET", _IMPORTS, params=params)
            assert (status, code_of(text)) == (422, "invalid_cursor"), params


def _same_instant(account_id: str) -> None:
    """Give every batch of the account one creation time."""
    when = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
    with database() as db:
        owned = ImportBatch.account_id == UUID(account_id)
        db.execute(update(ImportBatch).where(owned).values(created_at=when))
