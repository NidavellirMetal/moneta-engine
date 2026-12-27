"""Split templates. A preview proposes parts and does not register a line."""

from collections.abc import Callable
from uuid import UUID

from fastapi import FastAPI, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session as DbSession
from starlette.responses import JSONResponse, Response

from moneta.errors import finish, problem
from moneta.http import Bound, Clock, Listing, Opener, commit, load_page, require_user, send
from moneta.ledger.outcome import Outcome
from moneta.rules.actor import Actor
from moneta.rules.guard import as_response
from moneta.schemas.templates import SplitPreview, TemplatePage, TemplateView
from moneta.settings import Settings
from moneta.templates.bodies import PreviewBody, TemplateBody, TemplatePatch
from moneta.templates.preview import preview_template
from moneta.templates.store import (
    create_template,
    delete_template,
    page,
    update_template,
    view,
)

_Action = Callable[[DbSession], Outcome]


def add_template_routes(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the template routes."""
    _add_reads(app, settings, open_db, now)
    _add_writes(app, settings, open_db, now)


def _add_reads(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the list and preview routes."""

    @app.get("/api/v1/split-templates", response_model=TemplatePage)
    def list_templates(request: Request, limit: int = 50, cursor: str | None = None) -> Response:
        """List saved splits.

        Returns:
            One page, or a problem response.
        """
        bound = Bound(request, open_db, settings, now)
        return load_page(bound, cursor, limit, Listing(page, view, TemplatePage))

    @app.post("/api/v1/split-templates:preview", response_model=SplitPreview)
    def post_preview(body: PreviewBody, request: Request) -> Response:
        """Apply a template to one amount. Nothing is registered.

        Returns:
            The proposed parts, or a problem response.
        """
        return _run(
            request, settings, open_db, now, lambda db: preview_template(db, body), SplitPreview
        )


def _add_writes(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the create, update, and delete routes."""

    @app.post("/api/v1/split-templates", status_code=201, response_model=TemplateView)
    def post_template(body: TemplateBody, request: Request) -> Response:
        """Save a split. It does not register a line.

        Returns:
            The template, or a problem response.
        """
        return _run(
            request, settings, open_db, now, lambda db: create_template(db, body), TemplateView
        )

    @app.patch("/api/v1/split-templates/{template_id}", response_model=TemplateView)
    def patch_template(template_id: UUID, body: TemplatePatch, request: Request) -> Response:
        """Rename a template or replace its parts.

        Returns:
            The template, or a problem response.
        """
        return _run(
            request,
            settings,
            open_db,
            now,
            lambda db: update_template(db, template_id, body),
            TemplateView,
        )

    @app.delete("/api/v1/split-templates/{template_id}", status_code=204)
    def remove_template(
        template_id: UUID,
        request: Request,
        disable_rules: bool = False,
    ) -> Response:
        """Remove a saved split. A rule that names it can be disabled instead.

        Returns:
            An empty success, or a problem response.
        """
        signed = require_user(request, open_db, settings, now)
        if isinstance(signed, JSONResponse):
            return signed
        actor = Actor(UUID(signed.id), now())
        return _run(
            request,
            settings,
            open_db,
            now,
            lambda db: delete_template(db, template_id, actor, disable=disable_rules),
        )


def _run(
    request: Request,
    settings: Settings,
    open_db: Opener,
    now: Clock,
    action: _Action,
    model: type[BaseModel] | None = None,
) -> Response:
    """Run one template change and commit it when it succeeded.

    Returns:
        The JSON result, or a problem response.
    """
    signed = require_user(request, open_db, settings, now)
    if isinstance(signed, JSONResponse):
        return signed
    with open_db() as db:
        outcome = action(db)
        return _done(db, outcome, model)


def _done(db: DbSession, outcome: Outcome, model: type[BaseModel] | None) -> Response:
    """Commit a success. A refusal rolls the session back.

    Returns:
        The response.
    """
    if outcome.code == "referenced_by_rules":
        db.rollback()
        return as_response(outcome)
    if outcome.code is not None:
        db.rollback()
        code = outcome.code
        return problem(code, about="template")
    if commit(db) is not None:
        return problem("conflict", about="template")
    if model is None:
        return finish(Response(status_code=204))
    return send(model, outcome.body, outcome.status)
