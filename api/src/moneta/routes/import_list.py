"""List uploads and read one batch. Neither route registers a line."""

from uuid import UUID

from fastapi import FastAPI, Request
from starlette.responses import JSONResponse, Response

from moneta.cursors import Cursors
from moneta.errors import problem
from moneta.http import Clock, Opener, page_size, read_place, require_user, send
from moneta.schemas.imports import ImportPage, ImportView
from moneta.settings import Settings
from moneta.staging.history import batch_detail, list_batches


def add_import_list_routes(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the import history routes."""

    @app.get("/api/v1/imports", response_model=ImportPage)
    def list_imports(
        request: Request,
        limit: int = 50,
        cursor: str | None = None,
        account_id: UUID | None = None,
    ) -> Response:
        """List uploads, newest first.

        Returns:
            One page, or a problem response.
        """
        refused = _signed(request, settings, open_db, now)
        if refused is not None:
            return refused
        cursors = Cursors.of(settings.session_secret, "imports", account_id)
        after = read_place(cursors, cursor)
        if isinstance(after, JSONResponse):
            return after
        with open_db() as db:
            items, nxt = list_batches(db, account_id, after, page_size(limit))
        written = None if nxt is None else cursors.write(nxt)
        return send(ImportPage, {"items": items, "next_cursor": written})

    @app.get("/api/v1/imports/{batch_id}", response_model=ImportView)
    def read_import(batch_id: UUID, request: Request) -> Response:
        """Read one upload.

        Returns:
            The batch, or a missing response.
        """
        refused = _signed(request, settings, open_db, now)
        if refused is not None:
            return refused
        with open_db() as db:
            body = batch_detail(db, batch_id)
        if body is None:
            return problem("not_found")
        return send(ImportView, body)


def _signed(
    request: Request,
    settings: Settings,
    open_db: Opener,
    now: Clock,
) -> JSONResponse | None:
    """Require a session.

    Returns:
        A problem response, or None when the caller is signed in.
    """
    signed = require_user(request, open_db, settings, now)
    if isinstance(signed, JSONResponse):
        return signed
    return None
