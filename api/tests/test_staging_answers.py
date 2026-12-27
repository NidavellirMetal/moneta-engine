"""The inbox answers, read through their declared shapes."""

from uuid import UUID

from fastapi.testclient import TestClient

from auth_support import csrf, database
from import_support import _EXTRA, _household
from moneta.models import ImportRow
from moneta.schemas.staging import (
    ConfirmedView,
    EditedRowView,
    ExplanationView,
    LinkRef,
    ParsedView,
    ProposalView,
    RowPage,
    RowView,
    SkippedView,
    SummaryView,
)
from report_support import answer
from staging_flow import _stage

_ROWS = "/api/v1/staging/rows"


def test_a_staged_row_holds_the_line_and_its_proposal(account: tuple[TestClient, str]) -> None:
    """Both rows of the export, newest first, and the summary that counts them."""
    with _household(account) as (client, _name, account_id):
        batch = _stage(client, account_id, _EXTRA.encode())
        newer, older = _page(client, batch)
        _check_line(older)
        summary = answer(client, "/api/v1/staging/summary", SummaryView)
        _check_summary(summary, batch)
        assert newer.row_no > older.row_no


def test_each_decision_answers_in_its_shape(account: tuple[TestClient, str]) -> None:
    """Edited, confirmed, skipped, and reopened."""
    with _household(account) as (client, _name, account_id):
        batch = _stage(client, account_id, _EXTRA.encode())
        first, second = _page(client, batch)
        edited = _edited(client, first)
        assert (edited.edited, _proposal(edited).source) == (True, "manual")
        _check_confirm(client, edited)
        _check_skip_and_reopen(client, second.id)


def test_the_stored_explanation_and_link_are_sent(account: tuple[TestClient, str]) -> None:
    """What a later release or a refresh stored arrives with its values."""
    with _household(account) as (client, _name, account_id):
        batch = _stage(client, account_id, _EXTRA.encode())
        row_id = _page(client, batch)[0].id
        _store_extras(row_id)
        row = next(item for item in _page(client, batch) if item.id == row_id)
        _check_extras(row)


def test_a_broken_row_is_listed_as_stored(account: tuple[TestClient, str]) -> None:
    """A value of another type is neither converted nor a reason to fail the page."""
    with _household(account) as (client, _name, account_id):
        batch = _stage(client, account_id, _EXTRA.encode())
        row_id = _page(client, batch)[0].id
        _break(row_id)
        row = next(item for item in _page(client, batch) if item.id == row_id)
        assert row.parsed == {"amount_minor": "12"}
        assert row.proposal == {"allocations": "nope"}


def _page(client: TestClient, batch_id: str) -> list[RowView]:
    """Read the rows of one batch.

    Returns:
        The rows.
    """
    return answer(client, f"{_ROWS}?batch_id={batch_id}", RowPage).items


def _parsed(row: RowView) -> ParsedView:
    """Return the line of a well-formed row."""
    assert isinstance(row.parsed, ParsedView)
    return row.parsed


def _proposal(row: RowView) -> ProposalView:
    """Return the proposal of a well-formed row."""
    assert isinstance(row.proposal, ProposalView)
    return row.proposal


def _check_line(row: RowView) -> None:
    """The first line of the export, and one part for all of it."""
    line, proposed = _parsed(row), _proposal(row)
    assert (line.amount_minor, line.currency, line.value_date) == (-1050, "EUR", "2024-01-02")
    assert (line.balance_after_minor, line.fx_rate) == (8950, None)
    assert [part.amount_minor for part in proposed.allocations] == [-1050]
    assert (proposed.needs_split_hint, proposed.possible_duplicate_of) == (False, None)
    assert proposed.band == row.confidence_band


def _check_summary(summary: SummaryView, batch_id: str) -> None:
    """Two pending rows of one month in this batch."""
    mine = [item for item in summary.batches if item.batch_id == batch_id]
    assert [(item.count, item.total_minor) for item in mine] == [(2, -1250)]
    assert mine[0].bands.high + mine[0].bands.medium + mine[0].bands.low == 2
    assert mine[0].refresh_pending == summary.refresh_pending
    assert "2024-01" in [item.month for item in summary.months]
    assert sum(item.count for item in summary.scopes) >= 2


def _edited(client: TestClient, row: RowView) -> EditedRowView:
    """Send the proposed parts back as a person's edit.

    Returns:
        The row.
    """
    parts = [part.model_dump(mode="json") for part in _proposal(row).allocations]
    sent = client.patch(f"{_ROWS}/{row.id}", json={"allocations": parts}, headers=csrf(client))
    assert sent.status_code == 200, sent.text
    return EditedRowView.model_validate_json(sent.content)


def _check_confirm(client: TestClient, row: RowView) -> None:
    """One line is registered."""
    parts = [part.model_dump(mode="json") for part in _proposal(row).allocations]
    body = {"allocations": parts, "proposal_hash": row.proposal_hash}
    sent = client.post(f"{_ROWS}/{row.id}:confirm", json=body, headers=csrf(client))
    done = ConfirmedView.model_validate_json(sent.content)
    assert (done.status, len(done.txn_ids)) == ("confirmed", 1)


def _check_skip_and_reopen(client: TestClient, row_id: str) -> None:
    """A skipped row returns to pending."""
    body = {"row_ids": [row_id], "reason": "not_ours"}
    sent = client.post(f"{_ROWS}:skip", json=body, headers=csrf(client))
    skipped = SkippedView.model_validate_json(sent.content)
    assert (skipped.status, skipped.count) == ("skipped", 1)
    back = client.post(f"{_ROWS}/{row_id}:reopen", headers=csrf(client))
    assert RowView.model_validate_json(back.content).status == "pending"


def _store_extras(row_id: str) -> None:
    """Store a link, an unset scope, and a capped history."""
    with database() as db:
        row = db.get_one(ImportRow, UUID(row_id))
        link = {"type": "fx_fee", "parent_row_id": "r", "parent_txn_id": "t"}
        row.proposal = dict(row.proposal or {}) | {"link": link, "unresolved": "scope_required"}
        row.explanation = {"step": "history", "rule_id": "gone", "history_capped": True}


def _check_extras(row: RowView) -> None:
    """A rule that no longer exists has no name."""
    proposed = _proposal(row)
    assert proposed.link == LinkRef(type="fx_fee", parent_row_id="r", parent_txn_id="t")
    assert proposed.link is not None
    assert (proposed.link.parent_row_id, proposed.link.parent_txn_id) == ("r", "t")
    assert proposed.unresolved == "scope_required"
    why = row.explanation
    assert why == ExplanationView(
        step="history", rule_id="gone", rule_name=None, history_capped=True
    )
    assert why is not None
    assert (why.rule_name, why.history_capped) == (None, True)


def _break(row_id: str) -> None:
    """Leave the stored documents as no release writes them."""
    with database() as db:
        row = db.get_one(ImportRow, UUID(row_id))
        row.parsed = {"amount_minor": "12"}
        row.proposal = {"allocations": "nope"}
