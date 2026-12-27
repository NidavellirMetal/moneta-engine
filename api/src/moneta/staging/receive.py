"""Accept an upload: read the form in memory, and limit how much is in progress at once."""

from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from pathlib import PurePosixPath
from unicodedata import category
from uuid import UUID

import anyio
from python_multipart.multipart import parse_options_header
from starlette.datastructures import FormData, UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.requests import Request
from starlette.responses import JSONResponse

from moneta.errors import problem
from moneta_ingest.sniff import MAX_UPLOAD_BYTES

_FIELDS = frozenset({"account_id", "file", "profile_id"})


@dataclass(frozen=True)
class Received:
    """What an upload form holds."""

    account_id: UUID
    name: str
    data: bytes
    profile_id: UUID | None = None


class MemoryForm(MultiPartParser):
    """A multipart parser that never writes a statement to the disk."""

    # The body cap of the upload route is this same number, so no file grows past it.
    # The multipart framing and the account field travel with the file.
    spool_max_size = MAX_UPLOAD_BYTES + 65_536


class UploadGate:
    """What one process takes on: uploads in progress, and parsers running.

    Waiting for a parser is limited in time and a running parser is not, so the two have
    separate objects: a thread cannot be cancelled once it runs. Only the event loop changes
    the counters.

    Args:
        places: Uploads in progress at most, from the first byte of the body.
        parsers: Parser processes at most.
        wait_s: How long an upload waits for a parser.
    """

    def __init__(self, places: int = 4, parsers: int = 2, wait_s: float = 15.0) -> None:
        self.free = places
        self.wait_s = wait_s
        self.slots = anyio.Semaphore(parsers)
        self.parsing = anyio.CapacityLimiter(parsers)
        self.database = anyio.CapacityLimiter(places)

    @contextmanager
    def place(self) -> Iterator[bool]:
        """Take a place for one upload, without waiting.

        Yields:
            False when every place is taken.
        """
        if self.free == 0:
            yield False
            return
        self.free -= 1
        try:
            yield True
        finally:
            self.free += 1

    @asynccontextmanager
    async def slot(self) -> AsyncIterator[bool]:
        """Wait a limited time for a parser slot, and give it back at the end.

        Yields:
            False when none came free in time.
        """
        held = False
        with anyio.move_on_after(self.wait_s):
            await self.slots.acquire()
            held = True
        try:
            yield held
        finally:
            if held:
                self.slots.release()


async def read_form(request: Request) -> Received | JSONResponse:
    """Read the account, the file, and the optional mapping from the body.

    Returns:
        The upload, or a problem response.
    """
    media, _ = parse_options_header(request.headers.get("content-type"))
    if media != b"multipart/form-data":
        return _invalid()
    parser = MemoryForm(
        request.headers, request.stream(), max_files=1, max_fields=2, max_part_size=64
    )
    try:
        form = await parser.parse()
    except MultiPartException:
        return _invalid()
    try:
        return await _fields(form)
    finally:
        await form.close()


async def _fields(form: FormData) -> Received | JSONResponse:
    """Check the parts of a parsed form.

    Returns:
        The upload, or a problem response.
    """
    file, ids = form.get("file"), _ids(form)
    if not isinstance(file, UploadFile) or ids is None:
        return _invalid()
    account_id, profile_id = ids
    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        return problem("body_too_large")
    return Received(account_id, _name(file.filename or ""), data, profile_id)


def _ids(form: FormData) -> tuple[UUID, UUID | None] | None:
    """Read the account and the mapping, when the form holds no other or repeated field.

    Returns:
        The two ids, or None when the form is not one the route takes.
    """
    keys = [key for key, _value in form.multi_items()]
    if set(keys) - _FIELDS or len(keys) != len(set(keys)):
        return None
    account_id, profile_id = _id(form.get("account_id")), _id(form.get("profile_id"))
    if account_id is None or ("profile_id" in keys and profile_id is None):
        return None
    return account_id, profile_id


def _id(value: object) -> UUID | None:
    """Read a form field as a UUID.

    Returns:
        The id, or None when the field is absent or is not one.
    """
    if not isinstance(value, str):
        return None
    try:
        return UUID(value.strip())
    except ValueError:
        return None


def _invalid() -> JSONResponse:
    """Refuse a body that is not the expected form.

    Returns:
        The 422 problem.
    """
    return problem("invalid_body", about="upload")


def _name(raw: str) -> str:
    """Keep the last path segment of the uploaded name, without control characters.

    Returns:
        A short file name.
    """
    text = "".join(char for char in raw if category(char) != "Cc")
    cleaned = PurePosixPath(text.replace("\\", "/")).name.strip()
    return cleaned[:200] or "upload"
