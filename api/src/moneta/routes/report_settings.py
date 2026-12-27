"""Reference incomes and settlement adjustments. The reports read both."""

from uuid import UUID

from fastapi import FastAPI, Request
from starlette.responses import JSONResponse, Response

from moneta.cursors import Cursors
from moneta.errors import finish, problem
from moneta.http import (
    Clock,
    Opener,
    commit,
    missing,
    page_size,
    read_place,
    require_user,
    send,
)
from moneta.reports.inputs import (
    AdjustmentDraft,
    IncomesBody,
    add_adjustment,
    adjustment_page,
    adjustment_view,
    drop_adjustment,
    incomes,
    replace_incomes,
)
from moneta.schemas.report_settings import AdjustmentPage, AdjustmentView, IncomeList
from moneta.settings import Settings

_INCOMES = "/api/v1/settings/reference-income"
_ADJUSTMENTS = "/api/v1/settings/settlement-adjustments"


def add_report_setting_routes(
    app: FastAPI, settings: Settings, open_db: Opener, now: Clock
) -> None:
    """Register the routes."""
    _add_incomes(app, settings, open_db, now)
    _add_adjustments(app, settings, open_db, now)
    _add_changes(app, settings, open_db, now)


def _add_incomes(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the reference incomes."""

    @app.get(_INCOMES, response_model=IncomeList)
    def list_incomes(request: Request) -> Response:
        """List the reference incomes, oldest first.

        Returns:
            The whole list, or a problem response.
        """
        if isinstance(user := require_user(request, open_db, settings, now), JSONResponse):
            return user
        with open_db() as db:
            return send(IncomeList, incomes(db))

    @app.put(_INCOMES, response_model=IncomeList)
    def put_incomes(body: IncomesBody, request: Request) -> Response:
        """Replace the reference incomes.

        Returns:
            The stored list, or a problem response.
        """
        if isinstance(user := require_user(request, open_db, settings, now), JSONResponse):
            return user
        with open_db() as db:
            replace_incomes(db, body)
            db.commit()
            return send(IncomeList, incomes(db))


def _add_adjustments(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the list of adjustments."""

    @app.get(_ADJUSTMENTS, response_model=AdjustmentPage)
    def list_adjustments(request: Request, limit: int = 50, cursor: str | None = None) -> Response:
        """List settlement adjustments, newest first.

        Returns:
            One page, or a problem response.
        """
        if isinstance(user := require_user(request, open_db, settings, now), JSONResponse):
            return user
        cursors = Cursors.of(settings.session_secret, "adjustments", None)
        if isinstance(after := read_place(cursors, cursor), JSONResponse):
            return after
        with open_db() as db:
            items, nxt = adjustment_page(db, after, page_size(limit))
        token = None if nxt is None else cursors.write(nxt)
        return send(AdjustmentPage, AdjustmentPage(items=items, next_cursor=token))


def _add_changes(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the changes of adjustments."""

    @app.post(_ADJUSTMENTS, status_code=201, response_model=AdjustmentView)
    def create_adjustment(body: AdjustmentDraft, request: Request) -> Response:
        """Record an amount the payer owes the payee. A payment is a transfer line, not this.

        Returns:
            The adjustment, or a problem response.
        """
        if isinstance(user := require_user(request, open_db, settings, now), JSONResponse):
            return user
        with open_db() as db:
            row = add_adjustment(db, body, UUID(user.id))
            if row is None:
                return problem("invalid_body")
            if (code := commit(db)) is not None:
                return problem(code)
            return send(AdjustmentView, adjustment_view(row), 201)

    @app.delete(f"{_ADJUSTMENTS}/{{adjustment_id}}", status_code=204)
    def delete_adjustment(adjustment_id: UUID, request: Request) -> Response:
        """Delete an adjustment.

        Returns:
            An empty response, or a problem response.
        """
        if isinstance(user := require_user(request, open_db, settings, now), JSONResponse):
            return user
        with open_db() as db:
            if not drop_adjustment(db, adjustment_id, UUID(user.id)):
                return missing()
            db.commit()
        return finish(Response(status_code=204))
