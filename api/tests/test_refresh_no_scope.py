"""An account that lost its default scope is still refreshed. Synthetic rows only."""

from collections.abc import Iterator
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from import_support import _household
from ledger_support import call, code_of
from model_support import forget
from moneta.models import Account
from pipeline_support import (
    Line,
    confirm,
    confirmed,
    merchant,
    parts,
    proposal,
    rows_of,
    session,
    staged,
)
from refresh_support import refreshed


@pytest.fixture(autouse=True)
def fixture_clean() -> Iterator[None]:
    """Start and end with no jobs and nothing fitted."""
    forget()
    yield
    forget()


def test_a_row_that_needs_the_default_scope_stays_pending_without_one(
    account: tuple[TestClient, str],
) -> None:
    """The refresh succeeds, says why, and a person can set the scope and confirm."""
    with _household(account) as (client, _name, account_id):
        (row,) = staged(client, account_id, [Line(date(2024, 4, 2), f"COMPRA {merchant()}", -900)])
        scope = parts(row)[0]["scope_code"]
        _drop_scope(account_id)
        found = _refresh(client, row)
        assert parts(found)[0]["scope_code"] is None
        assert proposal(found)["unresolved"] == "scope_required"
        assert (proposal(found)["band"], found["status"]) == ("low", "pending")
        status, text = call(client, "POST", "/api/v1/staging:confirm", _chosen(found))
        assert (status, code_of(text)) == (422, "scope_required")
        status, text = confirm(client, found, scope=str(scope))
        assert status == 200, text


def test_history_still_names_the_scope(account: tuple[TestClient, str]) -> None:
    """Only a line that nothing else places is left without a scope."""
    shop = merchant()
    with _household(account) as (client, _name, account_id):
        confirmed(client, account_id, shop, 3, category="casa")
        (row,) = staged(client, account_id, [Line(date(2024, 4, 2), f"COMPRA {shop}", -900)])
        _drop_scope(account_id)
        found = _refresh(client, row)
        assert parts(found)[0]["scope_code"] is not None
        assert "unresolved" not in proposal(found)


def _chosen(row: dict[str, object]) -> dict[str, object]:
    """Select one row for the bulk confirmation, with an empty summary.

    Returns:
        The body.
    """
    return {
        "items": [{"row_id": row["id"], "proposal_hash": row["proposal_hash"]}],
        "attestation": {"by_scope": [], "total_count": 1, "total_minor": -900},
    }


def _drop_scope(account_id: str) -> None:
    """Take the default scope from an account."""
    with session() as db:
        db.execute(update(Account).where(Account.id == account_id).values(default_scope_id=None))
        db.commit()


def _refresh(client: TestClient, row: dict[str, object]) -> dict[str, object]:
    """Run one refresh of the row's batch in the worker.

    Returns:
        The row afterwards.
    """
    status, text = call(client, "POST", f"/api/v1/imports/{row['batch_id']}:reclassify")
    assert status == 200, text
    refreshed()
    (found,) = rows_of(client, str(row["batch_id"]))
    return found
