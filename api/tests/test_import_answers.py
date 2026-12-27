"""The upload and import answers, read through their declared shapes."""

from fastapi.testclient import TestClient

from auth_support import csrf
from import_support import _CSV, _household
from moneta.openapi_doc import build_document
from moneta.schemas.imports import (
    ImportPage,
    ImportView,
    RefreshView,
    RevertedImport,
    UploadedView,
)
from report_support import answer


def test_an_upload_is_listed_and_reverted(account: tuple[TestClient, str]) -> None:
    """The batch counts its pending rows, and its bands add up to them."""
    with _household(account) as (client, _name, account_id):
        sent = client.post(
            "/api/v1/imports",
            data={"account_id": account_id},
            files={"file": ("mov.csv", _CSV.encode(), "text/csv")},
            headers=csrf(client),
        )
        assert sent.status_code == 201, sent.text
        staged = UploadedView.model_validate_json(sent.content)
        assert (staged.status, staged.skipped, staged.possible_duplicates) == ("open", 0, 0)
        batch = answer(client, f"/api/v1/imports/{staged.id}", ImportView)
        _check_batch(batch, account_id, staged.pending)
        page = answer(client, f"/api/v1/imports?account_id={account_id}", ImportPage)
        assert page.items == [batch]
        _check_refresh(client, batch.id)
        _check_revert(client, batch.id)


def test_the_form_is_documented() -> None:
    """The document names the three fields, and FastAPI declares none of them itself."""
    text = str(build_document()["paths"])
    assert "multipart/form-data" in text
    assert "'required': ['account_id', 'file']" in text
    assert "'profile_id': {'type': 'string', 'format': 'uuid'}" in text


def _check_batch(batch: ImportView, account_id: str, pending: int) -> None:
    """A CSV export without balances has nothing to check. The upload queued a refresh."""
    assert (batch.account_id, batch.file_name, batch.status) == (account_id, "mov.csv", "open")
    assert (batch.pending, batch.confirmed, batch.lines) == (pending, 0, pending)
    assert batch.bands.high + batch.bands.medium + batch.bands.low == pending
    assert (batch.balance, batch.refresh_pending) == (None, True)


def _check_refresh(client: TestClient, batch_id: str) -> None:
    """Every pending row is asked for again."""
    sent = client.post(f"/api/v1/imports/{batch_id}:reclassify", headers=csrf(client))
    asked = RefreshView.model_validate_json(sent.content)
    assert asked.updated >= 1
    assert asked.job_id is not None


def _check_revert(client: TestClient, batch_id: str) -> None:
    """Nothing else was touched."""
    sent = client.post(f"/api/v1/imports/{batch_id}:revert", headers=csrf(client))
    undone = RevertedImport.model_validate_json(sent.content)
    assert (undone.id, undone.status) == (batch_id, "reverted")
    assert (undone.unlinked_count, undone.reopened_count) == (0, 0)
