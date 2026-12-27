"""Lint, suggestions, and rule portability. None of these register a line."""

from collections.abc import Callable
from datetime import timedelta
from typing import Annotated
from uuid import UUID

from fastapi import FastAPI, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession
from starlette.responses import JSONResponse, Response

from moneta.errors import problem
from moneta.http import (
    Bound,
    Clock,
    Opener,
    next_cursor,
    page_size,
    parse_cursor,
    require_user,
    send,
)
from moneta.http import commit as commit_db
from moneta.jobs.queue import enqueue
from moneta.ledger.outcome import Outcome
from moneta.models import RuleLint, RuleSuggestion
from moneta.rules.actor import Actor
from moneta.rules.document import ruleset_version
from moneta.rules.export_doc import export_document
from moneta.rules.import_doc import ImportBody, import_document
from moneta.schemas.rule_tools import (
    DraftView,
    FindingPage,
    ImportReport,
    QueuedCheck,
    RulesDocument,
    SuggestionPage,
    SuggestionState,
)
from moneta.settings import Settings

_Change = Callable[[DbSession, Actor], Outcome]
_Page = Callable[[DbSession, UUID | None, int], Outcome]


class DismissBody(BaseModel):
    """Close a suggestion, or hide it until a date."""

    model_config = ConfigDict(extra="forbid")

    snooze_days: Annotated[int, Field(ge=1, le=365)] | None = None


def add_diagnostic_routes(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register lint, suggestions, export, and import."""
    bound_settings = settings

    @app.get("/api/v1/rules:lint", response_model=FindingPage)
    def lint_page(request: Request, limit: int = 50, cursor: str | None = None) -> Response:
        """List stored findings.

        Returns:
            One page.
        """
        return _page(
            Bound(request, open_db, bound_settings, now), _lint, FindingPage, cursor, limit
        )

    @app.post("/api/v1/rules:lint", status_code=202, response_model=QueuedCheck)
    def lint_now(request: Request) -> Response:
        """Queue a lint pass now.

        Returns:
            The job.
        """
        return _run(Bound(request, open_db, bound_settings, now), _queue, QueuedCheck)

    @app.get("/api/v1/rule-suggestions", response_model=SuggestionPage)
    def suggestions(request: Request, limit: int = 50, cursor: str | None = None) -> Response:
        """List open suggestions.

        Returns:
            One page.
        """
        return _page(
            Bound(request, open_db, bound_settings, now), _suggest, SuggestionPage, cursor, limit
        )

    @app.post("/api/v1/rule-suggestions/{suggestion_id}:accept", response_model=DraftView)
    def accept(suggestion_id: UUID, request: Request) -> Response:
        """Return the prefilled draft. The suggestion stays open until a rule is saved with it.

        Returns:
            The draft.
        """
        bound = Bound(request, open_db, bound_settings, now)
        return _run(bound, lambda db, _actor: _accept(db, suggestion_id), DraftView)

    @app.post("/api/v1/rule-suggestions/{suggestion_id}:dismiss", response_model=SuggestionState)
    def dismiss(suggestion_id: UUID, body: DismissBody, request: Request) -> Response:
        """Hide a suggestion. Nothing is registered.

        Returns:
            The new status.
        """
        bound = Bound(request, open_db, bound_settings, now)
        return _run(
            bound, lambda db, actor: _dismiss(db, actor, suggestion_id, body), SuggestionState
        )

    @app.get("/api/v1/rules:export", response_model=RulesDocument)
    def exported(request: Request) -> Response:
        """Copy the ruleset. The file holds merchant names.

        Returns:
            The document.
        """
        bound = Bound(request, open_db, bound_settings, now)
        return _run(
            bound,
            lambda db, actor: Outcome(200, None, export_document(db, actor.now)),
            RulesDocument,
        )

    @app.post("/api/v1/rules:import", response_model=ImportReport)
    def imported(body: ImportBody, request: Request) -> Response:
        """Preview or apply a document. Apply writes every accepted row or none.

        Returns:
            The plan.
        """
        bound = Bound(request, open_db, bound_settings, now)
        return _run(bound, lambda db, actor: import_document(db, actor, body), ImportReport)


def _queue(db: DbSession, actor: Actor) -> Outcome:
    """Queue a manual lint.

    Returns:
        The job id.
    """
    payload: dict[str, object] = {"reason": "now", "ruleset_version": ruleset_version(db)}
    job = enqueue(db, "lint_rules", payload, actor.now)
    return Outcome(202, None, {"job_id": str(job.id)})


def _accept(db: DbSession, suggestion_id: UUID) -> Outcome:
    """Return the draft of an open suggestion. Nothing is written.

    Returns:
        The draft, or a refusal.
    """
    row = db.get(RuleSuggestion, suggestion_id)
    if row is None:
        return Outcome(404, "not_found", {})
    if row.status != "open":
        return Outcome(409, "conflict", {})
    return Outcome(200, None, row.proposed)


def _dismiss(db: DbSession, actor: Actor, suggestion_id: UUID, body: DismissBody) -> Outcome:
    """Dismiss or snooze one suggestion.

    Returns:
        The status.
    """
    row = db.get(RuleSuggestion, suggestion_id)
    if row is None:
        return Outcome(404, "not_found", {})
    if row.status != "open":
        return Outcome(409, "conflict", {})
    if body.snooze_days is None:
        row.status = "dismissed"
        row.snooze_until = None
    else:
        row.snooze_until = actor.now.date() + timedelta(days=body.snooze_days)
    until = None if row.snooze_until is None else row.snooze_until.isoformat()
    return Outcome(200, None, {"status": row.status, "snooze_until": until})


def _lint(db: DbSession, cursor: UUID | None, limit: int) -> Outcome:
    """One page of findings.

    Returns:
        The page.
    """
    stmt = select(RuleLint).order_by(RuleLint.id)
    if cursor is not None:
        stmt = stmt.where(RuleLint.id > cursor)
    rows = list(db.scalars(stmt.limit(limit + 1)))
    kept, nxt = next_cursor([row.id for row in rows], limit)
    items = [_lint_view(row) for row in rows[: len(kept)]]
    return Outcome(200, None, {"items": items, "next_cursor": nxt})


def _suggest(db: DbSession, cursor: UUID | None, limit: int) -> Outcome:
    """One page of open suggestions.

    Returns:
        The page.
    """
    stmt = select(RuleSuggestion).where(RuleSuggestion.status == "open").order_by(RuleSuggestion.id)
    if cursor is not None:
        stmt = stmt.where(RuleSuggestion.id > cursor)
    rows = list(db.scalars(stmt.limit(limit + 1)))
    kept, nxt = next_cursor([row.id for row in rows], limit)
    items = [_suggest_view(row) for row in rows[: len(kept)]]
    return Outcome(200, None, {"items": items, "next_cursor": nxt})


def _lint_view(row: RuleLint) -> dict[str, object]:
    """One finding.

    Returns:
        The JSON.
    """
    return {
        "id": str(row.id),
        "rule_id": str(row.rule_id),
        "code": row.code,
        "detail": row.detail,
        "ruleset_version": row.ruleset_version,
    }


def _suggest_view(row: RuleSuggestion) -> dict[str, object]:
    """One suggestion.

    Returns:
        The JSON. The merchant key is the household's own data.
    """
    until = None if row.snooze_until is None else row.snooze_until.isoformat()
    return {
        "id": str(row.id),
        "merchant_key": row.merchant_key,
        "sign": row.sign,
        "support": row.support,
        "share_bp": row.share_bp,
        "status": row.status,
        "snooze_until": until,
    }


def _page(
    bound: Bound, action: _Page, model: type[BaseModel], cursor: str | None, limit: int
) -> Response:
    """Return one page.

    Returns:
        The page, or a problem response.
    """
    person = require_user(bound.request, bound.open_db, bound.settings, bound.now)
    if isinstance(person, JSONResponse):
        return person
    parsed, error = parse_cursor(cursor)
    if error is not None:
        return problem("invalid_cursor")
    with bound.open_db() as db:
        return _sent(db, action(db, parsed, page_size(limit)), model)


def _run(bound: Bound, action: _Change, model: type[BaseModel]) -> Response:
    """Run one change.

    Returns:
        The JSON result, or a problem response.
    """
    signed = require_user(bound.request, bound.open_db, bound.settings, bound.now)
    if isinstance(signed, JSONResponse):
        return signed
    user_id = UUID(signed.id)
    with bound.open_db() as db:
        outcome = action(db, Actor(user_id, bound.now()))
        return _sent(db, outcome, model)


def _sent(db: DbSession, outcome: Outcome, model: type[BaseModel]) -> Response:
    """Commit a success. A refusal rolls back.

    Returns:
        The response.
    """
    code = outcome.code
    if code is not None:
        db.rollback()
        return problem(code, about="suggestion")
    failed = commit_db(db)
    if failed is not None:
        return problem("conflict", about="suggestion")
    return send(model, outcome.body, outcome.status)
