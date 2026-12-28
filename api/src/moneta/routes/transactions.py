"""Registered lines. Confirm remains the only way to register an imported line."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, Query, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session as DbSession
from starlette.responses import JSONResponse, Response

from moneta.cursors import Cursors, Mark
from moneta.errors import finish, problem
from moneta.http import (
    Bound,
    Clock,
    Opener,
    commit,
    page_size,
    read_place,
    require_user,
    send,
)
from moneta.ledger.bodies import AllocationReplace, BulkUpdate, LinkBody, ManualEntry, NoteEdit
from moneta.ledger.edit import bulk_update, edit_notes, replace_allocations
from moneta.ledger.entry import add_link, manual_entry, remove_link
from moneta.ledger.outcome import Outcome
from moneta.ledger.query import TxnDates, TxnFlags, TxnIds, TxnQuery, TxnText, list_txns, totals
from moneta.ledger.view import detail, page_items
from moneta.schemas.transactions import LinkView, TxnDetail, TxnPage, UpdatedView
from moneta.settings import Settings

_Action = Callable[[DbSession, UUID], Outcome]


def _dates(
    start: Annotated[date | None, Query(alias="from")] = None,
    to: date | None = None,
    amount_min: int | None = None,
    amount_max: int | None = None,
) -> TxnDates:
    """Read the date and amount filters.

    Returns:
        The date query.
    """
    return TxnDates(start, to, amount_min, amount_max)


def _words(
    kind: str | None = None,
    merchant_key: str | None = None,
    q: str | None = None,
    confirmed_by: UUID | None = None,
) -> TxnText:
    """Read the text filters.

    Returns:
        The text query.
    """
    return TxnText(kind, merchant_key, q, confirmed_by)


def _ids(
    account_ids: Annotated[list[UUID] | None, Query()] = None,
    scope_ids: Annotated[list[UUID] | None, Query()] = None,
    category_ids: Annotated[list[UUID] | None, Query()] = None,
    subcategory_ids: Annotated[list[UUID] | None, Query()] = None,
    tag_ids: Annotated[list[UUID] | None, Query()] = None,
    batch_id: UUID | None = None,
) -> TxnIds:
    """Read the identifier filters.

    Returns:
        The id query.
    """
    return TxnIds(
        tuple(sorted(account_ids or ())),
        tuple(sorted(scope_ids or ())),
        tuple(sorted(category_ids or ())),
        tuple(sorted(subcategory_ids or ())),
        tuple(sorted(tag_ids or ())),
        batch_id,
    )


@dataclass(frozen=True)
class _Page:
    """The page and the text filters of a ledger list."""

    dates: TxnDates
    words: TxnText
    cursor: str | None
    limit: int


def _page(
    dates: Annotated[TxnDates, Depends(_dates)],
    words: Annotated[TxnText, Depends(_words)],
    cursor: str | None = None,
    limit: int = 50,
) -> _Page:
    """Read the page filters.

    Returns:
        The page query.
    """
    return _Page(dates, words, cursor, limit)


def _flags(
    source: str | None = None,
    has_split: bool | None = None,
    linked: bool | None = None,
) -> TxnFlags:
    """Read the part and link flags.

    Returns:
        The flag query.
    """
    return TxnFlags(source, has_split, linked)


def _listed(
    db: DbSession, chosen: TxnQuery, cursors: Cursors, after: Mark | None, limit: int
) -> dict[str, object]:
    """Read one page and the totals of its filter.

    Returns:
        The list document.
    """
    rows, nxt = list_txns(db, chosen, after, limit)
    count, total = totals(db, chosen)
    return {
        "items": page_items(db, rows),
        "next_cursor": None if nxt is None else cursors.write(nxt),
        "count": count,
        "total_minor": total,
    }


def add_transaction_routes(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the ledger routes."""
    _add_read(app, settings, open_db, now)
    _add_edit(app, settings, open_db, now)
    _add_links(app, settings, open_db, now)


def _add_read(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the list and the detail."""

    @app.get("/api/v1/transactions", response_model=TxnPage)
    def list_transactions(
        request: Request,
        page: Annotated[_Page, Depends(_page)],
        ids: Annotated[TxnIds, Depends(_ids)],
        flags: Annotated[TxnFlags, Depends(_flags)],
    ) -> Response:
        """List registered lines.

        Returns:
            One page, or a problem response.
        """
        refused = _signed(request, settings, open_db, now)
        if refused is not None:
            return refused
        chosen = TxnQuery(page.dates, page.words, ids, flags)
        cursors = Cursors.of(settings.session_secret, "transactions", chosen)
        after = read_place(cursors, page.cursor)
        if isinstance(after, JSONResponse):
            return after
        with open_db() as db:
            body = _listed(db, chosen, cursors, after, page_size(page.limit))
        return send(TxnPage, body)

    @app.get("/api/v1/transactions/{txn_id}", response_model=TxnDetail)
    def read_transaction(txn_id: UUID, request: Request) -> Response:
        """Read one registered line.

        Returns:
            The line, or a problem response.
        """
        refused = _signed(request, settings, open_db, now)
        if refused is not None:
            return refused
        document = _load(open_db, txn_id)
        if document is None:
            return problem("not_found")
        return send(TxnDetail, document)


def _add_edit(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the note, allocation, bulk, and manual routes."""

    def run(request: Request, action: _Action, model: type[BaseModel] | None = None) -> Response:
        """Commit one edit.

        Returns:
            The response.
        """
        return _act(Bound(request, open_db, settings, now), action, model)

    @app.patch("/api/v1/transactions/{txn_id}", response_model=TxnDetail)
    def patch_notes(txn_id: UUID, body: NoteEdit, request: Request) -> Response:
        """Replace the note. Source fields stay as confirmed.

        Returns:
            The line, or a problem response.
        """
        return run(
            request, lambda db, user: edit_notes(db, txn_id, body.notes, user, now()), TxnDetail
        )

    @app.put("/api/v1/transactions/{txn_id}/allocations", response_model=TxnDetail)
    def put_allocations(txn_id: UUID, body: AllocationReplace, request: Request) -> Response:
        """Replace the parts. Their sum must equal the line.

        Returns:
            The line, or a problem response.
        """
        return run(
            request, lambda db, user: replace_allocations(db, txn_id, body, user, now()), TxnDetail
        )

    @app.post("/api/v1/transactions:bulk-update", response_model=UpdatedView)
    def post_bulk(body: BulkUpdate, request: Request) -> Response:
        """Set labels on every part of each selected line.

        Returns:
            The count, or a problem response.
        """
        return run(request, lambda db, user: bulk_update(db, body, user, now()), UpdatedView)

    @app.post("/api/v1/transactions", status_code=201, response_model=TxnDetail)
    def post_manual(body: ManualEntry, request: Request) -> Response:
        """Register a cash line. The form is the confirmation.

        Returns:
            The line, or a problem response.
        """
        return run(request, lambda db, user: manual_entry(db, body, user, now()), TxnDetail)


def _add_links(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the link routes."""

    def run(request: Request, action: _Action, model: type[BaseModel] | None = None) -> Response:
        """Commit one link change.

        Returns:
            The response.
        """
        return _act(Bound(request, open_db, settings, now), action, model)

    @app.post("/api/v1/transactions/{txn_id}/links", status_code=201, response_model=LinkView)
    def post_link(txn_id: UUID, body: LinkBody, request: Request) -> Response:
        """Link this line to another registered line.

        Returns:
            The link, or a problem response.
        """
        return run(request, lambda db, user: add_link(db, txn_id, body, user, now()), LinkView)

    @app.delete("/api/v1/transactions/{txn_id}/links/{link_id}", status_code=204)
    def delete_link(txn_id: UUID, link_id: UUID, request: Request) -> Response:
        """Remove a link that touches this line.

        Returns:
            An empty success, or a problem response.
        """
        return run(request, lambda db, user: remove_link(db, txn_id, link_id, user, now()))


def _signed(
    request: Request,
    settings: Settings,
    open_db: Opener,
    now: Clock,
) -> JSONResponse | None:
    """Return the refusal when the caller is not signed in.

    Returns:
        A problem response, or None.
    """
    user = require_user(request, open_db, settings, now)
    if isinstance(user, JSONResponse):
        return user
    return None


def _load(open_db: Opener, txn_id: UUID) -> dict[str, object] | None:
    """Read one line.

    Returns:
        The document, or None.
    """
    with open_db() as db:
        return detail(db, txn_id)


def _act(bound: Bound, action: _Action, model: type[BaseModel] | None) -> Response:
    """Run one mutation and commit it when it succeeded. No model means an empty answer.

    Returns:
        The JSON result, or a problem response.
    """
    user = require_user(bound.request, bound.open_db, bound.settings, bound.now)
    if isinstance(user, JSONResponse):
        return user
    with bound.open_db() as db:
        outcome = action(db, UUID(user.id))
        if outcome.code is not None:
            db.rollback()
            return _problem(outcome)
        refused = commit(db)
    return _saved(outcome, refused, model)


def _problem(outcome: Outcome) -> JSONResponse:
    """Build a problem response.

    Returns:
        The problem response.
    """
    code = outcome.code or "invalid_body"
    return problem(code)


def _saved(outcome: Outcome, refused: str | None, model: type[BaseModel] | None) -> Response:
    """Return the committed document, or the constraint failure.

    Returns:
        The response.
    """
    if refused == "allocation_sum_mismatch":
        return problem(refused)
    if refused is not None:
        return problem("conflict")
    if model is None:
        return finish(Response(status_code=204))
    return send(model, outcome.body, outcome.status)
