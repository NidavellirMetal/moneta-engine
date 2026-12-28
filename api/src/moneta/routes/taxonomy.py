"""Categories, subcategories, and merging one subcategory into another."""

from uuid import UUID

from fastapi import FastAPI, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select, update
from sqlalchemy.orm import Session as DbSession
from starlette.responses import JSONResponse, Response

from moneta.errors import problem
from moneta.http import (
    Bound,
    Clock,
    Listing,
    Opener,
    created,
    label_dump,
    label_text,
    labelled,
    load_page,
    missing,
    require_user,
    saved,
)
from moneta.models import Allocation, Category, LegacyLabelMap, Subcategory
from moneta.rules.actor import Actor
from moneta.rules.guard import (
    as_response,
    hold,
    rules_for_category,
    rules_for_subcategory,
)
from moneta.rules.rename import Rename, rename_subcategory
from moneta.schemas.taxonomy import (
    CategoryPage,
    CategoryView,
    SubcategoryPage,
    SubcategoryView,
)
from moneta.settings import Settings
from moneta.staging.renamed import lock_kept
from moneta_contracts.enums import BudgetClass
from moneta_contracts.labels import LocalizedLabel
from moneta_contracts.rules import Code
from moneta_contracts.taxonomy import CategoryDraft


class SubcategoryDraft(BaseModel):
    """A detail under one category."""

    model_config = ConfigDict(extra="forbid")

    code: Code
    label: LocalizedLabel
    active: bool | None = None


class CategoryPatch(BaseModel):
    """Fields a category edit may change."""

    model_config = ConfigDict(extra="forbid")

    label: LocalizedLabel | None = None
    budget_class: BudgetClass | None = None
    sort: int | None = None
    active: bool | None = None


class MergeBody(BaseModel):
    """The subcategory that keeps the source's references."""

    model_config = ConfigDict(extra="forbid")

    into_id: UUID


def _category(row: Category) -> dict[str, object]:
    """Copy a category.

    Returns:
        The category JSON.
    """
    body = labelled(row.id, row.code, row.label, row.kind)
    body["budget_class"] = row.budget_class
    body["sort"] = row.sort
    body["active"] = row.active
    return body


def _sub(row: Subcategory) -> dict[str, object]:
    """Copy a subcategory.

    Returns:
        The subcategory JSON.
    """
    body: dict[str, object] = {}
    body["id"] = str(row.id)
    body["category_id"] = str(row.category_id)
    body["code"] = row.code
    body["label"] = label_text(row.label)
    body["active"] = row.active
    return body


def add_taxonomy_routes(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register category and subcategory routes."""
    _add_categories(app, settings, open_db, now)
    _add_subcategories(app, settings, open_db, now)


def _add_categories(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the category routes."""
    __add_categories_0(app, settings, open_db, now)
    __add_categories_1(app, settings, open_db, now)
    __add_categories_2(app, settings, open_db, now)


def _categories(db: DbSession, parsed: UUID | None, limit: int) -> list[Category]:
    """Return one extra category so the page can name its cursor.

    Returns:
        The category rows.
    """
    stmt = select(Category).order_by(Category.id)
    if parsed is not None:
        stmt = stmt.where(Category.id > parsed)
    return list(db.scalars(stmt.limit(limit + 1)))


def __add_categories_0(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register one route."""
    listing = Listing(_categories, _category, CategoryPage)

    @app.get("/api/v1/categories", response_model=CategoryPage)
    def list_categories(request: Request, limit: int = 50, cursor: str | None = None) -> Response:
        """List categories.

        Returns:
            One page of categories, or a problem response.
        """
        return load_page(Bound(request, open_db, settings, now), cursor, limit, listing)


def __add_categories_1(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register one route."""

    @app.post("/api/v1/categories", status_code=201, response_model=CategoryView)
    def create_category(body: CategoryDraft, request: Request) -> Response:
        """Add a category.

        Returns:
            The new category, or a problem response.
        """
        if isinstance(user := require_user(request, open_db, settings, now), JSONResponse):
            return user
        row = Category(
            code=body.code,
            label=label_dump(body.label),
            kind=body.kind.value,
            budget_class=body.budget_class.value,
            sort=body.sort,
        )
        with open_db() as db:
            return created(db, row, _category, model=CategoryView)


def __add_categories_2(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register one route."""

    @app.patch("/api/v1/categories/{category_id}", response_model=CategoryView)
    def patch_category(
        category_id: UUID,
        body: CategoryPatch,
        request: Request,
        disable_rules: bool = False,
    ) -> Response:
        """Edit a category.

        Returns:
            The updated category, or a problem response.
        """
        if isinstance(user := require_user(request, open_db, settings, now), JSONResponse):
            return user
        with open_db() as db:
            row = db.get(Category, category_id)
            if row is None:
                return missing()
            actor = Actor(UUID(user.id), now())
            refusal = _apply_category(db, row, body, actor, disable=disable_rules)
            if refusal is not None:
                db.rollback()
                return refusal
            return saved(db, row, _category, model=CategoryView)


def _apply_category(
    db: DbSession,
    row: Category,
    body: CategoryPatch,
    actor: Actor,
    *,
    disable: bool,
) -> JSONResponse | None:
    """Copy a category patch when the budget still matches the kind.

    Returns:
        A problem response, or None when the row was updated.
    """
    budget = row.budget_class if body.budget_class is None else body.budget_class.value
    if not _budget_ok(row.kind, budget):
        return problem("invalid_body")
    if body.label is not None:
        row.label = label_dump(body.label)
    row.budget_class = budget
    if body.sort is not None:
        row.sort = body.sort
    held = _retire(db, row, body, actor, disable=disable)
    if held is not None:
        return held
    if body.active is not None:
        row.active = body.active
    return None


def _retire(
    db: DbSession,
    row: Category,
    body: CategoryPatch,
    actor: Actor,
    *,
    disable: bool,
) -> JSONResponse | None:
    """Disable the rules that name a category being deactivated.

    Returns:
        A problem response, or None when the category may change.
    """
    if body.active is not False or not row.active:
        return None
    blocked = hold(db, rules_for_category(db, row.code), actor, disable=disable)
    if blocked is not None:
        return as_response(blocked)
    return None


def _budget_ok(kind: str, budget: str) -> bool:
    """Return whether the budget class is legal for the kind."""
    if kind == "expense":
        return budget in {"fixed", "discretionary"}
    return budget == "none"


def _add_subcategories(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the subcategory routes."""
    _list_subcategories(app, settings, open_db, now)
    __add_subcategories_0(app, settings, open_db, now)
    __add_subcategories_1(app, settings, open_db, now)
    __add_subcategories_2(app, settings, open_db, now)


def _subcategories(
    db: DbSession, category_id: UUID, after: UUID | None, limit: int
) -> list[Subcategory]:
    """Return one extra subcategory so the page can name its cursor.

    Returns:
        The rows.
    """
    stmt = select(Subcategory).where(Subcategory.category_id == category_id)
    if after is not None:
        stmt = stmt.where(Subcategory.id > after)
    return list(db.scalars(stmt.order_by(Subcategory.id).limit(limit + 1)))


def _list_subcategories(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register the list of one category."""

    @app.get("/api/v1/categories/{category_id}/subcategories", response_model=SubcategoryPage)
    def list_subcategories(
        category_id: UUID, request: Request, limit: int = 50, cursor: str | None = None
    ) -> Response:
        """List the subcategories of a category, active or not.

        Returns:
            One page, or a problem response. An unknown category has an empty page.
        """

        def query(db: DbSession, after: UUID | None, size: int) -> list[Subcategory]:
            return _subcategories(db, category_id, after, size)

        listing = Listing(query, _sub, SubcategoryPage)
        return load_page(Bound(request, open_db, settings, now), cursor, limit, listing)


def __add_subcategories_0(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register one route."""

    @app.post(
        "/api/v1/categories/{category_id}/subcategories",
        status_code=201,
        response_model=SubcategoryView,
    )
    def create_subcategory(
        category_id: UUID,
        body: SubcategoryDraft,
        request: Request,
    ) -> Response:
        """Add a subcategory.

        Returns:
            The new subcategory, or a problem response.
        """
        if isinstance(user := require_user(request, open_db, settings, now), JSONResponse):
            return user
        active = True if body.active is None else body.active
        row = Subcategory(
            category_id=category_id,
            code=body.code,
            label=label_dump(body.label),
            active=active,
        )
        with open_db() as db:
            if db.get(Category, category_id) is None:
                return missing()
            return created(db, row, _sub, model=SubcategoryView)


def __add_subcategories_1(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register one route."""

    @app.patch("/api/v1/subcategories/{subcategory_id}", response_model=SubcategoryView)
    def patch_subcategory(
        subcategory_id: UUID,
        body: SubcategoryDraft,
        request: Request,
        disable_rules: bool = False,
    ) -> Response:
        """Replace a subcategory code and label.

        Returns:
            The updated subcategory, or a problem response.
        """
        if isinstance(user := require_user(request, open_db, settings, now), JSONResponse):
            return user
        with open_db() as db:
            row = db.get(Subcategory, subcategory_id)
            if row is None:
                return missing()
            actor = Actor(UUID(user.id), now())
            refusal = _apply_subcategory(db, row, body, actor, disable=disable_rules)
            if refusal is not None:
                db.rollback()
                return refusal
            return saved(db, row, _sub, model=SubcategoryView)


def _apply_subcategory(
    db: DbSession,
    row: Subcategory,
    body: SubcategoryDraft,
    actor: Actor,
    *,
    disable: bool,
) -> JSONResponse | None:
    """Copy a subcategory patch. Rules and templates follow a new code.

    Returns:
        A problem response, or None when the row was updated.
    """
    category = db.get_one(Category, row.category_id).code
    if body.code != row.code:
        lock_kept(db)
    if body.active is False and row.active:
        blocked = hold(db, rules_for_subcategory(db, category, row.code), actor, disable=disable)
        if blocked is not None:
            return as_response(blocked)
    if body.code != row.code:
        rename_subcategory(db, category, Rename(row.code, body.code, "rename"), actor)
    row.code = body.code
    row.label = label_dump(body.label)
    if body.active is not None:
        row.active = body.active
    return None


def __add_subcategories_2(app: FastAPI, settings: Settings, open_db: Opener, now: Clock) -> None:
    """Register one route."""

    @app.post("/api/v1/subcategories/{subcategory_id}:merge", response_model=SubcategoryView)
    def merge_subcategory(
        subcategory_id: UUID,
        body: MergeBody,
        request: Request,
    ) -> Response:
        """Move references from one subcategory onto another, then remove the source.

        Returns:
            The target subcategory, or a problem response.
        """
        if isinstance(user := require_user(request, open_db, settings, now), JSONResponse):
            return user
        if subcategory_id == body.into_id:
            return problem("merge_self")
        with open_db() as db:
            actor = Actor(UUID(user.id), now())
            merged = _merge(db, subcategory_id, body.into_id, actor)
            if isinstance(merged, JSONResponse):
                return merged
            return saved(db, merged, _sub, model=SubcategoryView)


def _merge(
    db: DbSession,
    source_id: UUID,
    into_id: UUID,
    actor: Actor,
) -> Subcategory | JSONResponse:
    """Rewrite references and delete the source.

    Returns:
        The target row, or a problem response.
    """
    source = db.get(Subcategory, source_id)
    target = db.get(Subcategory, into_id)
    if source is None or target is None:
        return missing()
    if source.category_id != target.category_id:
        return problem("same_category")
    lock_kept(db)
    db.execute(
        update(Allocation)
        .where(Allocation.subcategory_id == source_id)
        .values(subcategory_id=into_id)
    )
    db.execute(
        update(LegacyLabelMap)
        .where(LegacyLabelMap.subcategory_id == source_id)
        .values(subcategory_id=into_id)
    )
    category = db.get_one(Category, source.category_id)
    rename_subcategory(db, category.code, Rename(source.code, target.code, "merge"), actor)
    db.delete(source)
    return target
