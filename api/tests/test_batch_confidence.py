"""A batch says whether its balances add up, how sure its proposals are, and what waits."""

from uuid import UUID

from fastapi.testclient import TestClient

from auth_support import database
from import_support import _CSV, _EXTRA, _household
from json_support import document, documents
from ledger_support import call
from moneta.models import ImportBatch
from moneta_ingest.synthetic_books import _sample
from refresh_support import refreshed
from upload_support import send_file

_IMPORTS = "/api/v1/imports"


def test_a_balance_that_does_not_continue_is_reported(account: tuple[TestClient, str]) -> None:
    """The sample workbook has one break."""
    with _household(account) as (client, _name, account_id):
        batch = _staged(client, account_id, _sample(), "mov.xls")
        balance = _object(_read(client, batch), "balance")
        assert balance["mismatch_count"] == 1
        assert balance["mismatch_rows"] == [_row_numbers(client, batch)[2]]


def test_balances_that_add_up_and_files_without_them(account: tuple[TestClient, str]) -> None:
    """Zero breaks is a result; one line and an old batch have no result."""
    with _household(account) as (client, _name, account_id):
        even = _staged(client, account_id, _EXTRA.encode(), "even.csv")
        single = _staged(client, account_id, _CSV.encode(), "single.csv")
        assert _read(client, even)["balance"] == {"mismatch_count": 0, "mismatch_rows": []}
        assert _read(client, single)["balance"] is None
        _forget(even)
        assert _read(client, even)["balance"] is None


def test_a_batch_counts_its_bands_and_says_a_refresh_waits(
    account: tuple[TestClient, str],
) -> None:
    """The counts are of pending rows, on the batch, in the list, and in the summary."""
    with _household(account) as (client, _name, account_id):
        batch = _staged(client, account_id, _EXTRA.encode(), "mov.csv")
        first = _read(client, batch)
        assert first["refresh_pending"] is True
        assert sum(_counts(first)) == first["pending"] == 2
        _assert_listed(client, account_id, batch, first["bands"])
        refreshed()
        assert _read(client, batch)["refresh_pending"] is False
        assert _get(client, "/api/v1/staging/summary")["refresh_pending"] is False


def _assert_listed(client: TestClient, account_id: str, batch: str, bands: object) -> None:
    """The history and the summary give the same counts, and say the refresh waits."""
    listed = _get(client, f"{_IMPORTS}?account_id={account_id}")
    assert documents(listed["items"])[0]["bands"] == bands
    summary = _get(client, "/api/v1/staging/summary")
    mine = [row for row in documents(summary["batches"]) if row["batch_id"] == batch]
    assert mine[0]["bands"] == bands
    assert summary["refresh_pending"] is True
    assert sum(_counts(summary)) >= 2


def _staged(client: TestClient, account_id: str, data: bytes, name: str) -> str:
    """Upload a file.

    Returns:
        The batch id.
    """
    status, text = send_file(client, account_id, data, name)
    assert status == 201, text
    return str(document(text)["id"])


def _get(client: TestClient, path: str) -> dict[str, object]:
    """Read one document."""
    status, text = call(client, "GET", path)
    assert status == 200, text
    return document(text)


def _read(client: TestClient, batch_id: str) -> dict[str, object]:
    """Read one batch."""
    return _get(client, f"{_IMPORTS}/{batch_id}")


def _object(body: dict[str, object], key: str) -> dict[str, object]:
    """Read a nested object."""
    found = body[key]
    assert isinstance(found, dict)
    return {str(name): value for name, value in found.items()}


def _counts(body: dict[str, object]) -> list[int]:
    """The three band counts."""
    bands = _object(body, "bands")
    assert sorted(bands) == ["high", "low", "medium"]
    return [int(str(value)) for value in bands.values()]


def _row_numbers(client: TestClient, batch_id: str) -> list[int]:
    """The file rows of a batch, in file order."""
    page = _get(client, f"/api/v1/staging/rows?batch_id={batch_id}")
    return sorted(int(str(row["row_no"])) for row in documents(page["items"]))


def _forget(batch_id: str) -> None:
    """Leave the stats as an earlier release wrote them."""
    with database() as db:
        row = db.get_one(ImportBatch, UUID(batch_id))
        row.stats = {"pending": 2}
