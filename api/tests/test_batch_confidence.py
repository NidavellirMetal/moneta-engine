"""A batch says whether its balances add up, how sure its proposals are, and what waits."""

from uuid import UUID

from fastapi.testclient import TestClient

from auth_support import database
from import_support import _CSV, _EXTRA, _household
from json_support import document, documents
from ledger_support import call
from moneta.models import ImportBatch
from moneta.schemas.imports import BalanceCheck, Bands, ImportPage, ImportView
from moneta_ingest.synthetic_books import _sample
from refresh_support import refreshed
from report_support import answer
from upload_support import send_file

_IMPORTS = "/api/v1/imports"


def test_a_balance_that_does_not_continue_is_reported(account: tuple[TestClient, str]) -> None:
    """The sample workbook has one break."""
    with _household(account) as (client, _name, account_id):
        batch = _staged(client, account_id, _sample(), "mov.xls")
        balance = _read(client, batch).balance
        assert balance is not None
        assert balance.mismatch_count == 1
        assert balance.mismatch_rows == [_row_numbers(client, batch)[2]]


def test_balances_that_add_up_and_files_without_them(account: tuple[TestClient, str]) -> None:
    """Zero breaks is a result; one line and an old batch have no result."""
    with _household(account) as (client, _name, account_id):
        even = _staged(client, account_id, _EXTRA.encode(), "even.csv")
        single = _staged(client, account_id, _CSV.encode(), "single.csv")
        assert _read(client, even).balance == BalanceCheck(mismatch_count=0, mismatch_rows=[])
        assert _read(client, single).balance is None
        _forget(even)
        assert _read(client, even).balance is None


def test_a_batch_counts_its_bands_and_says_a_refresh_waits(
    account: tuple[TestClient, str],
) -> None:
    """The counts are of pending rows, on the batch, in the list, and in the summary."""
    with _household(account) as (client, _name, account_id):
        batch = _staged(client, account_id, _EXTRA.encode(), "mov.csv")
        first = _read(client, batch)
        assert first.refresh_pending
        bands = first.bands
        assert bands.high + bands.medium + bands.low == first.pending == 2
        _assert_listed(client, account_id, batch, bands)
        refreshed()
        assert not _read(client, batch).refresh_pending
        assert _get(client, "/api/v1/staging/summary")["refresh_pending"] is False


def _assert_listed(client: TestClient, account_id: str, batch: str, bands: Bands) -> None:
    """The history and the summary give the same counts, and say the refresh waits."""
    listed = answer(client, f"{_IMPORTS}?account_id={account_id}", ImportPage)
    assert listed.items[0].bands == bands
    summary = _get(client, "/api/v1/staging/summary")
    mine = [row for row in documents(summary["batches"]) if row["batch_id"] == batch]
    assert mine[0]["bands"] == bands.model_dump()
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


def _read(client: TestClient, batch_id: str) -> ImportView:
    """Read one batch."""
    return answer(client, f"{_IMPORTS}/{batch_id}", ImportView)


def _counts(body: dict[str, object]) -> list[int]:
    """The three band counts."""
    bands = body["bands"]
    assert isinstance(bands, dict)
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
