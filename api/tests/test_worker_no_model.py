"""A worker without a model keeps what a model proposed. Synthetic rows only."""

from collections.abc import Iterator
from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient

from import_support import _household
from ledger_support import call
from model_support import VERSION, fit, forget
from moneta.jobs.memory import reset_memory
from moneta.models import ModelRun
from pipeline_support import Line, confirmed, merchant, proposal, rows_of, session, staged
from refresh_support import refreshed

_WHEN = datetime(2024, 4, 1, tzinfo=UTC)


@pytest.fixture(autouse=True)
def fixture_clean() -> Iterator[None]:
    """Start and end with no jobs, no runs, and nothing fitted."""
    forget()
    yield
    forget()


def test_a_model_proposal_survives_a_worker_without_the_model(
    account: tuple[TestClient, str],
) -> None:
    """The active run cannot be fitted here, so the row is left as the model wrote it."""
    with _household(account) as (client, _name, account_id):
        row = _scored(client, account_id, merchant())
        reset_memory()
        kept = _refresh(client, row)
        assert proposal(kept) == proposal(row)
        assert kept["proposal_hash"] == row["proposal_hash"]


def test_history_still_replaces_it(account: tuple[TestClient, str]) -> None:
    """A step that now decides is used, with or without the model."""
    shop = merchant()
    with _household(account) as (client, _name, account_id):
        row = _scored(client, account_id, shop)
        reset_memory()
        confirmed(client, account_id, shop, 3, category="casa")
        assert proposal(_refresh(client, row))["source"] == "history"


def _scored(client: TestClient, account_id: str, shop: str) -> dict[str, object]:
    """Stage one purchase and let a worker with an active model score it.

    Returns:
        The row.
    """
    (row,) = staged(client, account_id, [Line(date(2024, 4, 2), f"COMPRA {shop}", -900)])
    fit()
    with session() as db:
        db.add(
            ModelRun(
                version=VERSION,
                trained_at=_WHEN,
                n_samples=8,
                metrics={},
                thresholds={},
                active=True,
            )
        )
        db.commit()
    found = _refresh(client, row)
    assert proposal(found)["source"] == "model"
    return found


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
