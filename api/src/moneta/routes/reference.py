"""Tags, merchant aliases, import profiles, and the legacy label map."""

from typing import Annotated
from uuid import UUID

from fastapi import FastAPI, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select, update
from sqlalchemy.orm import Session as DbSession
from starlette.responses import JSONResponse, Response

from moneta.errors import finish, problem
from moneta.http import (
    Bound,
    Clock,
    Listing,
    Opener,
    commit,
    created,
    load_page,
    missing,
    require_user,
    saved,
    send,
)
from moneta.jobs.merchants import queue_recompute
from moneta.models import ImportBatch, ImportProfile, LegacyLabelMap, MerchantAlias, Tag
from moneta.rules.actor import Actor
from moneta.rules.check import bad_regex
from moneta.rules.rename import Rename, rename_tag
from moneta.schemas.reference import (
    AliasPage,
    AliasView,
    AppliedView,
    LegacyPage,
    LegacyView,
    ProfilePage,
    ProfileView,
    TagPage,
    TagView,
)
from moneta.settings import Settings
from moneta.staging.profiles import CSV_PARSER
from moneta_contracts.enums import TagKind
from moneta_contracts.rules import Code
from moneta_contracts.statements import CsvProfile


class TagDraft(BaseModel):
    """A free-form tag."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(min_length=1, max_length=40)]
    kind: TagKind


class AliasDraft(BaseModel):
    """A merchant rewrite. A regular expression is in the RE2 syntax."""

    model_config = ConfigDict(extra="forbid")

    pattern: Annotated[str, Field(min_length=1, max_length=200)]
    is_regex: bool = False
    canonical: Annotated[str, Field(min_length=1, max_length=80)]
    priority: Annotated[int, Field(ge=0, le=1000)] = 0


class ProfileDraft(BaseModel):
    """A saved parser. The options of `generic_csv` are a column mapping."""

    model_config = ConfigDict(extra="forbid")

    code: Code
    name: Annotated[str, Field(min_length=1, max_length=80)]
    parser: Annotated[str, Field(min_length=1, max_length=40)]
    options: dict[str, object] = {}
    account_id: UUID | None = None

    @model_validator(mode="after")
    def a_mapping_can_read(self) -> "ProfileDraft":
        """Refuse a CSV profile that the parser could not use.

        Returns:
            This draft.
        """
        if self.parser == CSV_PARSER:
            CsvProfile.model_validate(self.options)
        return self


class LegacyDraft(BaseModel):
    """A legacy workbook label that has not been applied yet."""

    model_config = ConfigDict(extra="forbid")

    legacy_category: Annotated[str, Field(min_length=1, max_length=80)]
    legacy_label: Annotated[str, Field(min_length=1, max_length=80)]
    subcategory_id: UUID | None = None
    tag_ids: list[UUID] = []


class LegacyPatch(BaseModel):
    """A change to one legacy mapping."""

    model_config = ConfigDict(extra="forbid")

    subcategory_id: UUID | None = None
    tag_ids: list[UUID] | None = None


def add_reference_routes(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register tags, aliases, profiles, and the legacy map."""
    _add_tags(app, settings, open_db, now)
    _add_aliases(app, settings, open_db, now)
    _add_profiles(app, settings, open_db, now)
    _add_legacy(app, settings, open_db, now)


def _add_tags(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the tag routes."""
    __add_tags_0(app, settings, open_db, now)
    __add_tags_1(app, settings, open_db, now)
    __add_tags_2(app, settings, open_db, now)


def _tags(db: DbSession, parsed: UUID | None, limit: int) -> list[Tag]:
    """Return one extra tag so the page can name its cursor.

    Returns:
        The tag rows.
    """
    stmt = select(Tag).order_by(Tag.id)
    if parsed is not None:
        stmt = stmt.where(Tag.id > parsed)
    return list(db.scalars(stmt.limit(limit + 1)))


def __add_tags_0(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register one route."""

    @app.get("/api/v1/tags", response_model=TagPage)
    def list_tags(request: Request, limit: int = 50, cursor: str | None = None) -> Response:
        """List tags.

        Returns:
            One page of tags, or a problem response.
        """
        return load_page(
            Bound(request, open_db, settings, now), cursor, limit, Listing(_tags, _tag, TagPage)
        )


def __add_tags_1(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register one route."""

    @app.post("/api/v1/tags", status_code=201, response_model=TagView)
    def create_tag(body: TagDraft, request: Request) -> Response:
        """Add a tag.

        Returns:
            The new tag, or a problem response.
        """
        if isinstance(user := require_user(request, open_db, settings, now), JSONResponse):
            return user
        row = Tag(name=body.name, kind=body.kind.value)
        with open_db() as db:
            return created(db, row, _tag, model=TagView)


def __add_tags_2(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register one route."""

    @app.patch("/api/v1/tags/{tag_id}", response_model=TagView)
    def patch_tag(tag_id: UUID, body: TagDraft, request: Request) -> Response:
        """Replace a tag.

        Returns:
            The updated tag, or a problem response.
        """
        if isinstance(user := require_user(request, open_db, settings, now), JSONResponse):
            return user
        with open_db() as db:
            row = db.get(Tag, tag_id)
            if row is None:
                return missing()
            if body.name != row.name:
                rename_tag(db, Rename(row.name, body.name, "rename"), Actor(UUID(user.id), now()))
            row.name = body.name
            row.kind = body.kind.value
            return saved(db, row, _tag, model=TagView)


def _tag(row: Tag) -> dict[str, object]:
    """Copy a tag.

    Returns:
        The tag JSON.
    """
    view: dict[str, object] = {}
    view["id"] = str(row.id)
    view["name"] = row.name
    view["kind"] = row.kind
    return view


def _add_aliases(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the merchant-alias routes."""
    __add_aliases_0(app, settings, open_db, now)
    __add_aliases_1(app, settings, open_db, now)
    __add_aliases_2(app, settings, open_db, now)
    __add_aliases_3(app, settings, open_db, now)


def _aliases(db: DbSession, parsed: UUID | None, limit: int) -> list[MerchantAlias]:
    """Return one extra alias so the page can name its cursor.

    Returns:
        The alias rows.
    """
    stmt = select(MerchantAlias).order_by(MerchantAlias.id)
    if parsed is not None:
        stmt = stmt.where(MerchantAlias.id > parsed)
    return list(db.scalars(stmt.limit(limit + 1)))


def __add_aliases_0(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register one route."""

    @app.get("/api/v1/merchant-aliases", response_model=AliasPage)
    def list_aliases(request: Request, limit: int = 50, cursor: str | None = None) -> Response:
        """List merchant aliases.

        Returns:
            One page of aliases, or a problem response.
        """
        return load_page(
            Bound(request, open_db, settings, now),
            cursor,
            limit,
            Listing(_aliases, _alias, AliasPage),
        )


def __add_aliases_1(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register one route."""

    @app.post("/api/v1/merchant-aliases", status_code=201, response_model=AliasView)
    def create_alias(body: AliasDraft, request: Request) -> Response:
        """Add a merchant alias.

        Returns:
            The new alias, or a problem response.
        """
        if isinstance(user := require_user(request, open_db, settings, now), JSONResponse):
            return user
        if body.is_regex and bad_regex(body.pattern):
            return problem("invalid_regex")
        row = MerchantAlias(
            pattern=body.pattern,
            is_regex=body.is_regex,
            canonical=body.canonical,
            priority=body.priority,
        )
        with open_db() as db:
            return created(
                db, row, _alias, note=lambda: queue_recompute(db, now()), model=AliasView
            )


def __add_aliases_2(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register one route."""

    @app.patch("/api/v1/merchant-aliases/{alias_id}", response_model=AliasView)
    def patch_alias(alias_id: UUID, body: AliasDraft, request: Request) -> Response:
        """Replace a merchant alias.

        Returns:
            The updated alias, or a problem response.
        """
        if isinstance(user := require_user(request, open_db, settings, now), JSONResponse):
            return user
        if body.is_regex and bad_regex(body.pattern):
            return problem("invalid_regex")
        with open_db() as db:
            row = db.get(MerchantAlias, alias_id)
            if row is None:
                return missing()
            row.pattern = body.pattern
            row.is_regex = body.is_regex
            row.canonical = body.canonical
            row.priority = body.priority
            return saved(db, row, _alias, note=lambda: queue_recompute(db, now()), model=AliasView)


def __add_aliases_3(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register one route."""

    @app.delete("/api/v1/merchant-aliases/{alias_id}", status_code=204)
    def delete_alias(alias_id: UUID, request: Request) -> Response:
        """Delete a merchant alias.

        Returns:
            An empty response, or a problem response.
        """
        if isinstance(user := require_user(request, open_db, settings, now), JSONResponse):
            return user
        with open_db() as db:
            row = db.get(MerchantAlias, alias_id)
            if row is None:
                return missing()
            db.delete(row)
            queue_recompute(db, now())
            if commit(db) == "conflict":
                return problem("conflict")
        return finish(Response(status_code=204))


def _alias(row: MerchantAlias) -> dict[str, object]:
    """Copy an alias.

    Returns:
        The alias JSON.
    """
    return {
        "id": str(row.id),
        "pattern": row.pattern,
        "is_regex": row.is_regex,
        "canonical": row.canonical,
        "priority": row.priority,
    }


def _add_profiles(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the import-profile routes."""
    __add_profiles_0(app, settings, open_db, now)
    __add_profiles_1(app, settings, open_db, now)
    __add_profiles_2(app, settings, open_db, now)
    __add_profiles_3(app, settings, open_db, now)


def _profiles(db: DbSession, parsed: UUID | None, limit: int) -> list[ImportProfile]:
    """Return one extra profile so the page can name its cursor.

    Returns:
        The profile rows.
    """
    stmt = select(ImportProfile).order_by(ImportProfile.id)
    if parsed is not None:
        stmt = stmt.where(ImportProfile.id > parsed)
    return list(db.scalars(stmt.limit(limit + 1)))


def __add_profiles_0(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register one route."""

    @app.get("/api/v1/import-profiles", response_model=ProfilePage)
    def list_profiles(request: Request, limit: int = 50, cursor: str | None = None) -> Response:
        """List import profiles.

        Returns:
            One page of profiles, or a problem response.
        """
        return load_page(
            Bound(request, open_db, settings, now),
            cursor,
            limit,
            Listing(_profiles, _profile, ProfilePage),
        )


def __add_profiles_1(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register one route."""

    @app.post("/api/v1/import-profiles", status_code=201, response_model=ProfileView)
    def create_profile(body: ProfileDraft, request: Request) -> Response:
        """Add an import profile.

        Returns:
            The new profile, or a problem response.
        """
        if isinstance(user := require_user(request, open_db, settings, now), JSONResponse):
            return user
        row = ImportProfile(
            code=body.code,
            name=body.name,
            parser=body.parser,
            options=body.options,
            account_id=body.account_id,
        )
        with open_db() as db:
            return created(db, row, _profile, model=ProfileView)


def __add_profiles_2(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register one route."""

    @app.put("/api/v1/import-profiles/{profile_id}", response_model=ProfileView)
    def replace_profile(profile_id: UUID, body: ProfileDraft, request: Request) -> Response:
        """Replace an import profile. Files that were read with it stay as they are.

        Returns:
            The updated profile, or a problem response.
        """
        if isinstance(user := require_user(request, open_db, settings, now), JSONResponse):
            return user
        with open_db() as db:
            row = db.get(ImportProfile, profile_id)
            if row is None:
                return missing()
            row.code, row.name, row.parser = body.code, body.name, body.parser
            row.options, row.account_id = body.options, body.account_id
            return saved(db, row, _profile, model=ProfileView)


def __add_profiles_3(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register one route."""

    @app.delete("/api/v1/import-profiles/{profile_id}", status_code=204)
    def delete_profile(profile_id: UUID, request: Request) -> Response:
        """Delete an import profile. The imports that used it stay.

        Returns:
            An empty response, or a problem response.
        """
        if isinstance(user := require_user(request, open_db, settings, now), JSONResponse):
            return user
        with open_db() as db:
            row = db.get(ImportProfile, profile_id)
            if row is None:
                return missing()
            used = update(ImportBatch).where(ImportBatch.profile_id == profile_id)
            db.execute(used.values(profile_id=None))
            db.delete(row)
            if commit(db) == "conflict":
                return problem("conflict")
        return finish(Response(status_code=204))


def _profile(row: ImportProfile) -> dict[str, object]:
    """Copy a profile.

    Returns:
        The profile JSON.
    """
    account = None if row.account_id is None else str(row.account_id)
    return {
        "id": str(row.id),
        "code": row.code,
        "name": row.name,
        "parser": row.parser,
        "options": row.options,
        "account_id": account,
    }


def _add_legacy(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the legacy-label routes."""
    __add_legacy_0(app, settings, open_db, now)
    __add_legacy_1(app, settings, open_db, now)
    __add_legacy_2(app, settings, open_db, now)
    __add_legacy_3(app, settings, open_db, now)


def _maps(db: DbSession, parsed: UUID | None, limit: int) -> list[LegacyLabelMap]:
    """Return one extra mapping so the page can name its cursor.

    Returns:
        The mapping rows.
    """
    stmt = select(LegacyLabelMap).order_by(LegacyLabelMap.id)
    if parsed is not None:
        stmt = stmt.where(LegacyLabelMap.id > parsed)
    return list(db.scalars(stmt.limit(limit + 1)))


def __add_legacy_0(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register one route."""

    @app.get("/api/v1/legacy-label-map", response_model=LegacyPage)
    def list_legacy(request: Request, limit: int = 50, cursor: str | None = None) -> Response:
        """List legacy label mappings.

        Returns:
            One page of mappings, or a problem response.
        """
        return load_page(
            Bound(request, open_db, settings, now),
            cursor,
            limit,
            Listing(_maps, _legacy, LegacyPage),
        )


def __add_legacy_1(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register one route."""

    @app.post("/api/v1/legacy-label-map", status_code=201, response_model=LegacyView)
    def create_legacy(body: LegacyDraft, request: Request) -> Response:
        """Add a legacy mapping.

        Returns:
            The new mapping, or a problem response.
        """
        if isinstance(user := require_user(request, open_db, settings, now), JSONResponse):
            return user
        row = LegacyLabelMap(
            legacy_category=body.legacy_category,
            legacy_label=body.legacy_label,
            subcategory_id=body.subcategory_id,
            tag_ids=list(body.tag_ids),
        )
        with open_db() as db:
            return created(db, row, _legacy, model=LegacyView)


def __add_legacy_2(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register one route."""

    @app.patch(
        "/api/v1/legacy-label-map/{mapping_id}",
        response_model=LegacyView,
    )
    def patch_legacy(mapping_id: UUID, body: LegacyPatch, request: Request) -> Response:
        """Point a legacy mapping at a subcategory and tags.

        Returns:
            The updated mapping, or a problem response.
        """
        if isinstance(user := require_user(request, open_db, settings, now), JSONResponse):
            return user
        with open_db() as db:
            row = db.get(LegacyLabelMap, mapping_id)
            if row is None:
                return missing()
            if "subcategory_id" in body.model_fields_set:
                row.subcategory_id = body.subcategory_id
            if body.tag_ids is not None:
                row.tag_ids = list(body.tag_ids)
            return saved(db, row, _legacy, model=LegacyView)


def __add_legacy_3(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register one route."""

    @app.post("/api/v1/legacy-label-map:apply", response_model=AppliedView)
    def apply_legacy(request: Request) -> Response:
        """Mark mapped rows as applied.

        Returns:
            How many rows were marked.
        """
        if isinstance(user := require_user(request, open_db, settings, now), JSONResponse):
            return user
        with open_db() as db:
            pending = list(
                db.scalars(
                    select(LegacyLabelMap).where(
                        LegacyLabelMap.subcategory_id.is_not(None),
                        LegacyLabelMap.applied.is_(False),
                    )
                )
            )
            for row in pending:
                row.applied = True
            db.commit()
        return send(AppliedView, {"applied": len(pending)})


def _legacy(row: LegacyLabelMap) -> dict[str, object]:
    """Copy a legacy mapping.

    Returns:
        The mapping JSON.
    """
    sub = None if row.subcategory_id is None else str(row.subcategory_id)
    return {
        "id": str(row.id),
        "legacy_category": row.legacy_category,
        "legacy_label": row.legacy_label,
        "subcategory_id": sub,
        "tag_ids": [str(item) for item in row.tag_ids],
        "applied": row.applied,
    }
