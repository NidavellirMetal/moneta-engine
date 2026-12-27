"""Who can sign in, so that a line can name the person who confirmed it."""

from uuid import UUID

from fastapi import FastAPI, Request
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession
from starlette.responses import Response

from moneta.http import Bound, Clock, Listing, Opener, load_page
from moneta.models import AppUser
from moneta.schemas.users import UserPage
from moneta.settings import Settings


def add_user_routes(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the list of users. The username stays private."""
    listing = Listing(_users, _view, UserPage)

    @app.get("/api/v1/users", response_model=UserPage)
    def list_users(request: Request, limit: int = 50, cursor: str | None = None) -> Response:
        """List the users, also a disabled one, because older lines name them.

        Returns:
            One page of users, or a problem response.
        """
        return load_page(Bound(request, open_db, settings, now), cursor, limit, listing)


def _users(db: DbSession, parsed: UUID | None, limit: int) -> list[AppUser]:
    """Return one extra user so the page can name its cursor.

    Returns:
        The user rows.
    """
    stmt = select(AppUser).order_by(AppUser.id)
    if parsed is not None:
        stmt = stmt.where(AppUser.id > parsed)
    return list(db.scalars(stmt.limit(limit + 1)))


def _view(row: AppUser) -> dict[str, object]:
    """Copy the public fields of a user.

    Returns:
        The user JSON.
    """
    return {"id": str(row.id), "display_name": row.display_name}
