"""Opaque list cursors: the place after the last line of a page, in newest-first order.

A cursor holds every sort column, and names its list and a digest of the filters. It is signed,
so an edited one, and one of another list or filter, is refused (APP-PAGE-002).
"""

import base64
import hashlib
import hmac
from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, ValidationError

_MAC_BYTES = 16
_MAX = 400


class BadCursor(Exception):
    """The text is not a cursor of this list and these filters."""


@dataclass(frozen=True, slots=True)
class Mark:
    """The sort columns of one line.

    A list of dated lines sets `day`, which a staged line can lack. A list ordered by the time
    of writing sets `at` instead.
    """

    day: date | None
    id: UUID
    at: datetime | None = None


class _Place(BaseModel):
    """What a cursor carries: list, filter digest, the sort value, and id."""

    model_config = ConfigDict(extra="forbid")

    n: str
    f: str
    d: date | None
    i: UUID
    t: datetime | None = None


@dataclass(frozen=True)
class Cursors:
    """Write and read the cursors of one list under one set of filters."""

    secret: bytes
    listing: str
    digest: str

    @classmethod
    def of(cls, secret: str, listing: str, filters: object) -> "Cursors":
        """Bind to a list and its filters, whose `repr` states every value.

        Returns:
            The codec.
        """
        digest = hashlib.sha256(repr(filters).encode()).hexdigest()[:32]
        return cls(secret.encode(), listing, digest)

    def write(self, mark: Mark) -> str:
        """Return the cursor that starts after `mark`."""
        place = _Place(n=self.listing, f=self.digest, d=mark.day, i=mark.id, t=mark.at)
        body = _text(place.model_dump_json().encode())
        return f"{body}.{self._signature(body)}"

    def read(self, raw: str | None) -> Mark | None:
        """Return the place a cursor names, or None for the first page.

        Raises:
            BadCursor: The text is not one this list wrote for these filters.
        """
        if not raw:
            return None
        body, _dot, signature = raw.partition(".")
        if len(raw) > _MAX or not raw.isascii():
            raise BadCursor
        if not hmac.compare_digest(signature, self._signature(body)):
            raise BadCursor
        place = _place(body)
        if (place.n, place.f) != (self.listing, self.digest):
            raise BadCursor
        return Mark(place.d, place.i, place.t)

    def _signature(self, body: str) -> str:
        """Sign the encoded body, apart from every other use of the secret.

        Returns:
            The signature text.
        """
        mac = hmac.new(self.secret, b"cursor\0" + body.encode(), hashlib.sha256)
        return _text(mac.digest()[:_MAC_BYTES])


def _text(raw: bytes) -> str:
    """Return base64url text without padding."""
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _place(body: str) -> _Place:
    """Decode a signed body.

    Returns:
        The place.

    Raises:
        BadCursor: The body is not a place, which a signed body of an older shape can be.
    """
    try:
        return _Place.model_validate_json(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except (ValueError, ValidationError) as error:
        raise BadCursor from error
