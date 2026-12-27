"""The saved views of a user: a name for the filters of a list."""

from typing import Annotated, Self

from fastapi import FastAPI, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.orm import Session as DbSession
from starlette.responses import JSONResponse, Response

from moneta.errors import problem
from moneta.http import Clock, Opener, commit, require_user, send
from moneta.models import Setting
from moneta.schemas.report_settings import SavedViewList
from moneta.settings import Settings
from moneta_contracts.rules import Code

_PATH = "/api/v1/settings/saved-views"


class ViewDraft(BaseModel):
    """One view. `query` is the query string of the page, without the question mark."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(min_length=1, max_length=60)]
    page: Code
    query: Annotated[str, Field(max_length=1000, pattern=r"^[!-~]*$")]


class ViewsBody(BaseModel):
    """The whole list. It replaces the stored one."""

    model_config = ConfigDict(extra="forbid")

    items: Annotated[list[ViewDraft], Field(max_length=50)]

    @model_validator(mode="after")
    def one_name_for_each_page(self) -> Self:
        """Refuse two views of a page with the same name.

        Returns:
            This body.

        Raises:
            ValueError: A name is repeated.
        """
        if len({(item.page, item.name.casefold()) for item in self.items}) != len(self.items):
            message = "a name is repeated"
            raise ValueError(message)
        return self


def add_saved_view_routes(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the routes."""

    @app.get(_PATH, response_model=SavedViewList)
    def list_views(request: Request) -> Response:
        """List the saved views of the signed-in user.

        Returns:
            The whole list, or a problem response.
        """
        if isinstance(user := require_user(request, open_db, settings, now), JSONResponse):
            return user
        with open_db() as db:
            return send(SavedViewList, {"items": _stored(db, user.id)})

    @app.put(_PATH, response_model=SavedViewList)
    def put_views(body: ViewsBody, request: Request) -> Response:
        """Replace the saved views of the signed-in user.

        Returns:
            The stored list, or a problem response.
        """
        if isinstance(user := require_user(request, open_db, settings, now), JSONResponse):
            return user
        with open_db() as db:
            db.merge(Setting(key=_key(user.id), value=body.model_dump()["items"]))
            if (code := commit(db)) is not None:
                return problem(code)
            return send(SavedViewList, {"items": _stored(db, user.id)})


def _key(user_id: str) -> str:
    """Return the setting that holds the views of a user."""
    return f"saved_views.{user_id}"


def _stored(db: DbSession, user_id: str) -> object:
    """Return the stored views, or none."""
    row = db.get(Setting, _key(user_id))
    return [] if row is None else row.value
