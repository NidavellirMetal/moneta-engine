"""Upload a file into the inbox. Parsing and the database run off the event loop."""

import hashlib
from dataclasses import dataclass
from functools import partial
from uuid import UUID

import anyio
from fastapi import FastAPI, Request
from sqlalchemy.exc import IntegrityError
from starlette.responses import JSONResponse, Response

from moneta.errors import finish, problem, title_of
from moneta.http import Clock, Opener, require_user, send
from moneta.locks import lock_account
from moneta.models import Account
from moneta.schemas.imports import UploadedView
from moneta.settings import Settings
from moneta.staging.identity import identity_of, wrong_account
from moneta.staging.profiles import csv_profile
from moneta.staging.receive import Received, UploadGate, read_form
from moneta.staging.stage import StagedBatch, Upload, existing_batch, stage_file
from moneta_contracts.api import Problem
from moneta_contracts.errors import FieldError
from moneta_contracts.statements import CsvProfile, ParsedStatement
from moneta_ingest.errors import ParseError, SandboxError
from moneta_ingest.generic_csv import parse_csv
from moneta_ingest.registry import parser_for
from moneta_ingest.sandbox import run_parser
from moneta_ingest.sniff import is_text, sniff

# The client left before the answer, so nobody reads this status.
_GONE = 499

_UUID: dict[str, str] = {"type": "string", "format": "uuid"}
# The form is documented here and read only by `read_form`, which bounds it. The body is not
# marked required: the document had no body before, and the breaking-change check refuses a new
# required one. A request without it is refused all the same.
_FORM: dict[str, object] = {
    "requestBody": {
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["account_id", "file"],
                    "properties": {
                        "account_id": _UUID,
                        "file": {"type": "string", "format": "binary"},
                        "profile_id": _UUID,
                    },
                }
            }
        },
    }
}


@dataclass(frozen=True)
class _Intake:
    """What the upload route needs after it has read the form."""

    open_db: Opener
    now: Clock
    gate: UploadGate
    identifier_key: str


def add_upload_route(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the upload route and the gate of this application."""
    gate = UploadGate()
    app.state.uploads = gate
    intake = _Intake(open_db, now, gate, settings.identifier_key)

    @app.post(
        "/api/v1/imports",
        status_code=201,
        response_model=UploadedView,
        openapi_extra=_FORM,
    )
    async def upload(request: Request) -> Response:
        """Stage one file. The ledger is unchanged.

        Returns:
            The batch counts, or a problem response.
        """
        user = await anyio.to_thread.run_sync(
            require_user, request, open_db, settings, now, limiter=gate.database
        )
        if isinstance(user, JSONResponse):
            return user
        with gate.place() as admitted:
            if not admitted:
                return _busy()
            form = await read_form(request)
            if isinstance(form, JSONResponse):
                return form
            return await _import(request, intake, UUID(user.id), form)


async def _import(request: Request, intake: _Intake, user_id: UUID, file: Received) -> Response:
    """Check, parse, and stage one file. No transaction is open during the parse.

    Returns:
        The batch, or a problem response.
    """
    admitted = await anyio.to_thread.run_sync(_admit, intake, file, limiter=intake.gate.database)
    if isinstance(admitted, JSONResponse):
        return admitted
    parsed = await parse_in_slot(request, intake.gate, file.data, admitted)
    if isinstance(parsed, Response):
        return parsed
    return await anyio.to_thread.run_sync(
        _stage, intake, user_id, file, parsed, limiter=intake.gate.database
    )


async def parse_in_slot(
    request: Request, gate: UploadGate, data: bytes, profile: CsvProfile | None = None
) -> ParsedStatement | Response:
    """Wait for a parser slot, then parse in a thread.

    A client that left while waiting is not parsed for. Once the parse starts it runs to the
    end, and the file is stored: a retry is told which batch holds it.

    Returns:
        The statement, or a problem response.
    """
    async with gate.slot() as held:
        if not held:
            return _busy()
        if await request.is_disconnected():
            return Response(status_code=_GONE)
        return await anyio.to_thread.run_sync(_statement, data, profile, limiter=gate.parsing)


def _statement(data: bytes, profile: CsvProfile | None) -> ParsedStatement | JSONResponse:
    """Parse with the named mapping, or by what the bytes look like. No row is written.

    Returns:
        The statement, or a problem response.
    """
    try:
        if profile is not None:
            return _mapped(data, profile)
        parser = parser_for(sniff(data))
        if parser is not None:
            return run_parser(parser, data)
        code = "unsupported_type"
    except ParseError as exc:
        code = exc.code
    except SandboxError:
        return problem("parser_unavailable")
    return problem(code)


def _mapped(data: bytes, profile: CsvProfile) -> ParsedStatement | JSONResponse:
    """Read a CSV with a saved mapping.

    A file of another encoding or without the mapped columns, or one the mapping finds no
    line in, does not fit. A bad cell keeps its own code.

    Returns:
        The statement, or the mismatch.

    Raises:
        ParseError: The file has the columns and a cell cannot be read.
    """
    if not is_text(data):
        return problem("profile_mismatch")
    try:
        statement = run_parser(partial(parse_csv, profile=profile), data)
    except ParseError as exc:
        if exc.code not in ("header_missing", "unsupported_type"):
            raise
        return problem("profile_mismatch")
    return statement if statement.lines else problem("profile_mismatch")


def _admit(intake: _Intake, file: Received) -> CsvProfile | JSONResponse | None:
    """Refuse what needs no parse, and read the mapping the upload names.

    Returns:
        The mapping, None for the built-in parsers, or the problem response.
    """
    with intake.open_db() as db:
        account = db.get(Account, file.account_id)
        if account is None or account.default_scope_id is None:
            return _unscoped()
        prior = existing_batch(db, file.account_id, _digest(file.data))
        if prior is not None:
            return _duplicate(prior)
        if file.profile_id is None:
            return None
        found = csv_profile(db, file.profile_id, file.account_id)
    return problem(found) if isinstance(found, str) else found


def _stage(intake: _Intake, user_id: UUID, file: Received, parsed: ParsedStatement) -> Response:
    """Insert the inbox rows in one transaction that holds the account.

    The lock is taken first, so the file is compared with every upload committed before it.

    Returns:
        The batch, or a problem response.
    """
    account_id, data = file.account_id, file.data
    digest = _digest(data)
    with intake.open_db() as db:
        try:
            account = lock_account(db, account_id)
            if account is None or account.default_scope_id is None:
                return _unscoped()
            prior = existing_batch(db, account_id, digest)
            if prior is not None:
                return _duplicate(prior)
            identity = identity_of(intake.identifier_key, parsed.account_hint)
            if wrong_account(db, account, parsed, identity):
                return problem("account_mismatch")
            upload = Upload(file.name, parsed.parser, data, parsed, identity, file.profile_id)
            staged = stage_file(db, account, user_id, upload, intake.now())
            db.commit()
        except IntegrityError:
            db.rollback()
            found = existing_batch(db, account_id, digest)
            if found is None:
                return problem("conflict", about="upload")
            return _duplicate(found)
    return send(UploadedView, _view(staged), 201)


def _busy() -> JSONResponse:
    """Tell the client to come back.

    Returns:
        The 503 problem.
    """
    return problem("busy", about="upload", retry_after=10)


def _unscoped() -> JSONResponse:
    """Refuse an account that cannot take lines.

    Returns:
        The 422 problem.
    """
    return problem("scope_required")


def _duplicate(batch_id: UUID) -> JSONResponse:
    """Report the batch that already holds this file.

    Returns:
        The 409 response.
    """
    body = Problem(
        title=title_of("already_imported"),
        status=409,
        code="already_imported",
        errors=[FieldError(pointer="/batch_id", code="already_imported", message=str(batch_id))],
    )
    return finish(
        JSONResponse(body.model_dump(), status_code=409, media_type="application/problem+json")
    )


def _view(batch: StagedBatch) -> dict[str, object]:
    """Copy the public batch counts.

    Returns:
        The response document.
    """
    return {
        "id": str(batch.id),
        "status": "open",
        "pending": batch.pending,
        "skipped": batch.skipped,
        "possible_duplicates": batch.possible_duplicates,
    }


def _digest(data: bytes) -> bytes:
    """Hash the upload. The bytes themselves are not stored.

    Returns:
        The SHA-256 digest.
    """
    return hashlib.sha256(data).digest()
