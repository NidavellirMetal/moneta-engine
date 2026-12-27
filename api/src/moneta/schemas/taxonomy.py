"""Answers of the category routes."""

from moneta.schemas.base import Page, View


class CategoryView(View):
    """A category. `label` maps a locale to its text."""

    id: str
    code: str
    label: dict[str, str]
    kind: str
    budget_class: str
    sort: int
    active: bool


class CategoryPage(Page[CategoryView]):
    """One page of categories."""


class SubcategoryView(View):
    """A detail under one category."""

    id: str
    category_id: str
    code: str
    label: dict[str, str]
    active: bool


class SubcategoryPage(Page[SubcategoryView]):
    """One page of the subcategories of a category."""
