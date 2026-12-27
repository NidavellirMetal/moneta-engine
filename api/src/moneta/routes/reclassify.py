"""Reclassify previews. Applying a preview is a job. It does not register a line."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import FastAPI, Header, Query, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session as DbSession
from starlette.responses import JSONResponse, Response

from moneta.errors import problem
from moneta.http import Bound, Clock, Opener, page_size, parse_cursor, require_user, send
from moneta.http import commit as commit_db
from moneta.ledger.outcome import Outcome
from moneta.rules.actor import Actor
from moneta.runs.apply import queue_apply
from moneta.runs.bodies import ApplyBody, RunBody
from moneta.runs.preview import open_run
from moneta.runs.read import list_runs, read_items, read_run
from moneta.runs.revert import revert_run
from moneta.schemas.reclassify import (
    QueuedRunView,
    RevertedView,
    RunItemPage,
    RunPage,
    RunView,
    WrittenView,
)
from moneta.settings import Settings

_Action = Callable[[DbSession, Actor], Outcome]
_Reader = Callable[[DbSession, UUID | None, int], Outcome]


@dataclass(frozen=True)
class _Window:
    """The page a list request asks for."""

    limit: int
    cursor: str | None


_APPLY = "/api/v1/reclassify-runs/{run_id}:apply"
# Only an apply that queues a job answers 202, with a shape of its own.
_QUEUED = 202


def add_reclassify_routes(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the reclassify preview routes."""

    @app.post("/api/v1/reclassify-runs", status_code=201, response_model=RunView)
    def preview(body: RunBody, request: Request) -> Response:
        """Store a preview. Registered lines are not changed.

        Returns:
            The preview.
        """
        bound = Bound(request, open_db, settings, now)
        return _run(bound, RunView, lambda db, actor: open_run(db, actor, body))

    @app.get("/api/v1/reclassify-runs", response_model=RunPage)
    def listed(request: Request, limit: int = 50, cursor: str | None = None) -> Response:
        """List previews.

        Returns:
            One page.
        """
        return _page(
            Bound(request, open_db, settings, now), RunPage, _Window(limit, cursor), list_runs
        )

    @app.get("/api/v1/reclassify-runs/{run_id}", response_model=RunView)
    def one(run_id: UUID, request: Request) -> Response:
        """Return one preview.

        Returns:
            The preview.
        """
        bound = Bound(request, open_db, settings, now)
        return _run(bound, RunView, lambda db, _actor: read_run(db, run_id))

    @app.get("/api/v1/reclassify-runs/{run_id}/items", response_model=RunItemPage)
    def items(
        run_id: UUID,
        request: Request,
        limit: int = 50,
        cursor: str | None = None,
        scope_change: Annotated[
            bool, Query(description="Only the lines that would change scope.")
        ] = False,
    ) -> Response:
        """Return the lines a preview would change.

        Returns:
            One page.
        """
        return _page(
            Bound(request, open_db, settings, now),
            RunItemPage,
            _Window(limit, cursor),
            lambda db, after, size: read_items(db, run_id, after, size, scope_only=scope_change),
        )

    @app.post(_APPLY, response_model=WrittenView, responses={202: {"model": QueuedRunView}})
    def apply(
        run_id: UUID,
        body: ApplyBody,
        request: Request,
        if_match: Annotated[str | None, Header()] = None,
    ) -> Response:
        """Queue the accepted lines when the preview is still current.

        Returns:
            The job, or a refusal.
        """
        match = "" if if_match is None else if_match.strip().strip('"')
        bound = Bound(request, open_db, settings, now)
        return _run(
            bound, WrittenView, lambda db, actor: queue_apply(db, actor, run_id, body, match)
        )

    @app.post("/api/v1/reclassify-runs/{run_id}:revert", response_model=RevertedView)
    def revert(run_id: UUID, request: Request) -> Response:
        """Restore lines that still match the applied preview.

        Returns:
            How many lines were restored.
        """
        bound = Bound(request, open_db, settings, now)
        return _run(bound, RevertedView, lambda db, actor: revert_run(db, actor, run_id))


def _page(bound: Bound, model: type[BaseModel], window: _Window, read: _Reader) -> Response:
    """Return one page.

    Returns:
        The page, or a problem response.
    """
    parsed, error = parse_cursor(window.cursor)
    if error is not None:
        return problem("invalid_cursor")
    signed = require_user(bound.request, bound.open_db, bound.settings, bound.now)
    if isinstance(signed, JSONResponse):
        return signed
    with bound.open_db() as db:
        return _sent(db, model, read(db, parsed, page_size(window.limit)))


def _run(bound: Bound, model: type[BaseModel], action: _Action) -> Response:
    """Run one preview change.

    Returns:
        The JSON result, or a problem response.
    """
    signed = require_user(bound.request, bound.open_db, bound.settings, bound.now)
    if isinstance(signed, JSONResponse):
        return signed
    user_id = UUID(signed.id)
    actor = Actor(user_id, bound.now())
    with bound.open_db() as db:
        return _sent(db, model, action(db, actor))


def _sent(db: DbSession, model: type[BaseModel], outcome: Outcome) -> Response:
    """Commit a success. A stale preview is kept. Any other refusal rolls back.

    Returns:
        The response.
    """
    if outcome.code == "preview_stale":
        if commit_db(db) is not None:
            return problem("conflict", about="preview")
        return problem("preview_stale")
    if outcome.code is not None:
        db.rollback()
        return problem(outcome.code, about="preview")
    if commit_db(db) is not None:
        return problem("conflict", about="preview")
    shape = QueuedRunView if outcome.status == _QUEUED else model
    response = send(shape, outcome.body, outcome.status)
    match = outcome.body.get("result_hash")
    if isinstance(match, str):
        response.headers["etag"] = f'"{match}"'
    return response
