"""Cashback programmes and entries."""

from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession
from starlette.responses import JSONResponse, Response

from moneta.cursors import Cursors
from moneta.errors import problem
from moneta.http import (
    Bound,
    Clock,
    Listing,
    Opener,
    commit,
    load_page,
    page_size,
    read_place,
    require_user,
    send,
)
from moneta.ledger.cashback import (
    EntryQuery,
    ProgramPatch,
    change_program,
    entry_page,
    program_view,
)
from moneta.models import CashbackProgram
from moneta.schemas.cashback import EntryPage, ProgramPage, ProgramView
from moneta.settings import Settings

_Year = Annotated[int | None, Query(ge=1900, le=2200)]


def _filters(
    program: str | None = None, year: _Year = None, statement_id: UUID | None = None
) -> EntryQuery:
    """Read the filters of the entry list.

    Returns:
        The query.
    """
    return EntryQuery(program, year, statement_id)


def add_cashback_routes(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the cashback routes."""
    _add_programs(app, settings, open_db, now)
    _add_patch(app, settings, open_db, now)
    _add_entries(app, settings, open_db, now)


def _programs(db: DbSession, after: UUID | None, limit: int) -> list[CashbackProgram]:
    """Return one extra programme so the page can name its cursor.

    Returns:
        The rows.
    """
    stmt = select(CashbackProgram).order_by(CashbackProgram.id)
    if after is not None:
        stmt = stmt.where(CashbackProgram.id > after)
    return list(db.scalars(stmt.limit(limit + 1)))


def _program_json(row: CashbackProgram) -> dict[str, object]:
    """Return the programme as the page sends it."""
    return program_view(row).model_dump()


def _add_programs(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the programme list."""
    listing = Listing(_programs, _program_json, ProgramPage)

    @app.get("/api/v1/cashback/programs", response_model=ProgramPage)
    def list_programs(request: Request, limit: int = 50, cursor: str | None = None) -> Response:
        """List cashback programmes, active or not.

        Returns:
            One page, or a problem response.
        """
        return load_page(Bound(request, open_db, settings, now), cursor, limit, listing)


def _add_patch(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register programme edits."""

    @app.patch("/api/v1/cashback/programs/{program_id}", response_model=ProgramView)
    def patch_program(program_id: UUID, body: ProgramPatch, request: Request) -> Response:
        """Edit a programme.

        Returns:
            The programme, or a problem response.
        """
        if isinstance(user := require_user(request, open_db, settings, now), JSONResponse):
            return user
        with open_db() as db:
            code = change_program(db, program_id, body) or commit(db)
            if code is not None:
                return problem(code, about="program")
            return send(ProgramView, program_view(db.get_one(CashbackProgram, program_id)))


def _add_entries(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the entry list."""

    @app.get("/api/v1/cashback/entries", response_model=EntryPage)
    def list_entries(
        request: Request,
        chosen: Annotated[EntryQuery, Depends(_filters)],
        limit: int = 50,
        cursor: str | None = None,
    ) -> Response:
        """List cashback entries, newest first.

        Returns:
            One page, or a problem response.
        """
        if isinstance(user := require_user(request, open_db, settings, now), JSONResponse):
            return user
        cursors = Cursors.of(settings.session_secret, "cashback", chosen)
        if isinstance(after := read_place(cursors, cursor), JSONResponse):
            return after
        with open_db() as db:
            items, nxt = entry_page(db, chosen, after, page_size(limit))
        token = None if nxt is None else cursors.write(nxt)
        return send(EntryPage, EntryPage(items=items, next_cursor=token))
