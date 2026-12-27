"""Card statements: the list and one statement."""

from typing import Annotated
from uuid import UUID

from fastapi import FastAPI, Query, Request
from starlette.responses import JSONResponse, Response

from moneta.cursors import Cursors
from moneta.errors import problem
from moneta.http import Clock, Opener, page_size, read_place, require_user, send
from moneta.ledger.statements import StatementQuery, statement_detail, statement_page
from moneta.schemas.statements import StatementDetail, StatementPage
from moneta.settings import Settings

_Year = Annotated[int | None, Query(ge=1900, le=2200)]


def add_statement_routes(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the statement routes."""
    _add_list(app, settings, open_db, now)
    _add_read(app, settings, open_db, now)


def _add_list(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the list."""

    @app.get("/api/v1/statements", response_model=StatementPage)
    def list_statements(
        request: Request,
        account_id: UUID | None = None,
        year: _Year = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> Response:
        """List card statements, newest first.

        Returns:
            One page, or a problem response.
        """
        if isinstance(user := require_user(request, open_db, settings, now), JSONResponse):
            return user
        chosen = StatementQuery(account_id, year)
        cursors = Cursors.of(settings.session_secret, "statements", chosen)
        if isinstance(after := read_place(cursors, cursor), JSONResponse):
            return after
        with open_db() as db:
            items, nxt = statement_page(db, chosen, after, page_size(limit))
        token = None if nxt is None else cursors.write(nxt)
        return send(StatementPage, StatementPage(items=items, next_cursor=token))


def _add_read(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register one statement."""

    @app.get("/api/v1/statements/{statement_id}", response_model=StatementDetail)
    def read_statement(statement_id: UUID, request: Request) -> Response:
        """Read a statement with its lines and its debit.

        Returns:
            The statement, or a problem response.
        """
        if isinstance(user := require_user(request, open_db, settings, now), JSONResponse):
            return user
        with open_db() as db:
            found = statement_detail(db, statement_id)
        return problem("not_found") if found is None else send(StatementDetail, found)
