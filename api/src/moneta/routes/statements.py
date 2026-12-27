"""Card statements: the list, one statement, and the debit a person chooses for it."""

from typing import Annotated
from uuid import UUID

from fastapi import FastAPI, Query, Request
from pydantic import BaseModel, ConfigDict
from starlette.responses import JSONResponse, Response

from moneta.cursors import Cursors
from moneta.errors import finish, problem
from moneta.http import Clock, Opener, commit, page_size, read_place, require_user, send
from moneta.ledger.settlement import set_debit, unset_debit
from moneta.ledger.statements import StatementQuery, statement_detail, statement_page
from moneta.schemas.statements import StatementDetail, StatementPage
from moneta.settings import Settings

_Year = Annotated[int | None, Query(ge=1900, le=2200)]
_DEBIT = "/api/v1/statements/{statement_id}/settlement"


class DebitBody(BaseModel):
    """The bank line a person says pays the statement."""

    model_config = ConfigDict(extra="forbid")

    txn_id: UUID


def add_statement_routes(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the statement routes."""
    _add_list(app, settings, open_db, now)
    _add_read(app, settings, open_db, now)
    _add_set(app, settings, open_db, now)
    _add_unset(app, settings, open_db, now)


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


def _add_set(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the choice of a debit."""

    @app.put(_DEBIT, response_model=StatementDetail)
    def put_debit(statement_id: UUID, body: DebitBody, request: Request) -> Response:
        """Set the debit of a statement. It replaces the one that is set.

        Returns:
            The statement, or a problem response.
        """
        if isinstance(user := require_user(request, open_db, settings, now), JSONResponse):
            return user
        with open_db() as db:
            code = set_debit(db, statement_id, body.txn_id, UUID(user.id)) or commit(db)
            found = None if code else statement_detail(db, statement_id)
        if found is None:
            return problem(code or "not_found", about="statement")
        return send(StatementDetail, found)


def _add_unset(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the removal of a debit."""

    @app.delete(_DEBIT, status_code=204)
    def delete_debit(statement_id: UUID, request: Request) -> Response:
        """Remove the debit of a statement.

        Returns:
            Nothing, or a problem response.
        """
        if isinstance(user := require_user(request, open_db, settings, now), JSONResponse):
            return user
        with open_db() as db:
            code = unset_debit(db, statement_id, UUID(user.id)) or commit(db)
        return problem(code) if code else finish(Response(status_code=204))
