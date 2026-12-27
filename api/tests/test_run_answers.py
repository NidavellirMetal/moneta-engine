"""The preview, job, and model answers, read through their declared shapes."""

from datetime import UTC, datetime
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import delete

from auth_support import csrf
from import_support import _household
from ledger_support import call, register
from moneta.models import ModelRun
from moneta.schemas.model import JobView, ModelView
from moneta.schemas.reclassify import (
    QueuedRunView,
    RevertedView,
    RunItem,
    RunItemPage,
    RunPage,
    RunView,
    WrittenView,
)
from reclassify_support import accept, perform, preview, rule, scope_of, window
from report_support import answer
from rule_lifecycle_support import _category
from test_worker import _db

_RUNS = "/api/v1/reclassify-runs"
_YES: dict[str, object] = {"accept_label_changes": True}


def test_a_preview_names_what_would_change(account: tuple[TestClient, str]) -> None:
    """One line moves from its category to the one of the rule. No scope changes."""
    with _household(account) as (client, _name, account_id):
        run = _read(client, _opened(client, account_id))
        assert (run.kind, run.status) == ("rule", "previewed")
        assert (run.counts.would_change, run.counts.scope_changes) == (1, 0)
        assert (run.counts.skipped_manual, run.counts.skipped_linked) == (0, 0)
        assert run.rule_id is not None and run.ruleset_version >= 1
        listed = answer(client, f"{_RUNS}?limit=200", RunPage)
        assert run in listed.items
        item = _item(client, run.id)
        _check_item(item, scope_of(item.txn_id))


def test_an_applied_preview_is_restored(account: tuple[TestClient, str]) -> None:
    """Queued, written once, a no-op the second time, and reverted."""
    with _household(account) as (client, _name, account_id):
        run = _read(client, _opened(client, account_id))
        status, text = accept(client, run.id, run.result_hash, _YES)
        assert status == 202, text
        queued = QueuedRunView.model_validate_json(text)
        assert (queued.status, queued.written) == ("applying", 1)
        job = answer(client, f"/api/v1/jobs/{queued.job_id}", JobView)
        assert (job.kind, job.status, job.attempts) == ("apply_reclassify_run", "queued", 0)
        perform(run.id)
        done = _read(client, run.id)
        assert (done.status, done.counts.skipped_modified) == ("applied", 0)
        _check_repeat(client, done)
        sent = client.post(f"{_RUNS}/{run.id}:revert", headers=csrf(client))
        restored = RevertedView.model_validate_json(sent.content)
        assert (restored.reverted, restored.skipped_modified) == (1, 0)


def test_the_model_and_its_job_are_read(account: tuple[TestClient, str]) -> None:
    """The active run keeps its decimal strings, and a retrain answers with its job."""
    version = uuid4().hex
    with _household(account) as (client, _name, account_id):
        register(client, account_id)
        status, text = call(client, "POST", "/api/v1/model:retrain")
        assert status == 202, text
        job = JobView.model_validate_json(text)
        assert (job.kind, job.status, job.last_error_code) == ("retrain_model", "queued", None)
        assert datetime.fromisoformat(job.run_after).tzinfo is not None
        _store_model(version)
        try:
            _check_model(answer(client, "/api/v1/model", ModelView), version)
        finally:
            _drop_model(version)


def _opened(client: TestClient, account_id: str) -> str:
    """Preview a rule that keeps the scope of one registered line.

    Returns:
        The run id.
    """
    txn_id = register(client, account_id)
    code, _category_id = _category(client)
    rule_id = rule(client, code, scope_of(txn_id), None)
    status, text = preview(client, window(rule_id, account_id))
    assert status == 201, text
    return RunView.model_validate_json(text).id


def _read(client: TestClient, run_id: str) -> RunView:
    """Read one preview.

    Returns:
        The preview.
    """
    return answer(client, f"{_RUNS}/{run_id}", RunView)


def _item(client: TestClient, run_id: str) -> RunItem:
    """Read the only line of a preview.

    Returns:
        The line.
    """
    page = answer(client, f"{_RUNS}/{run_id}/items", RunItemPage)
    assert page.next_cursor is None
    assert len(page.items) == 1
    return page.items[0]


def _check_item(item: RunItem, scope: str) -> None:
    """The amount and the scope stay. The proposed part names the rule that decided."""
    assert (item.applied, item.scope_change, item.after.scope_change) == (False, False, False)
    before, after = item.before.parts[0], item.after.parts[0]
    assert (before.amount_minor, after.amount_minor) == (-1050, -1050)
    assert (before.scope_code, after.scope_code) == (scope, scope)
    assert (after.source, after.rule_version, after.model_version) == ("rule", 1, None)
    assert (before.id is not None, after.id) == (True, None)


def _check_repeat(client: TestClient, done: RunView) -> None:
    """A second apply queues nothing."""
    status, text = accept(client, done.id, done.result_hash, _YES)
    assert status == 200, text
    again = WrittenView.model_validate_json(text)
    assert (again.status, again.written) == ("applied", 0)


def _store_model(version: str) -> None:
    """Activate a run, as a retrain would."""
    with _db() as db:
        db.add(
            ModelRun(
                version=version,
                trained_at=datetime(2024, 6, 1, tzinfo=UTC),
                n_samples=3,
                metrics={"coverage": "0.50"},
                thresholds={"high_confidence_threshold": "0.85"},
                active=True,
            )
        )


def _drop_model(version: str) -> None:
    """Delete the run that the test activated."""
    with _db() as db:
        db.execute(delete(ModelRun).where(ModelRun.version == version))


def _check_model(model: ModelView, version: str) -> None:
    """The answer is the stored run."""
    assert (model.version, model.n_samples, model.active) == (version, 3, True)
    assert model.metrics == {"coverage": "0.50"}
    assert model.thresholds == {"high_confidence_threshold": "0.85"}
    assert model.trained_at.startswith("2024-06-01")
