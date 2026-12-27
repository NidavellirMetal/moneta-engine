"""Answers of the split template routes."""

from pydantic import Field

from moneta.schemas.base import Page, View


class TemplatePartView(View):
    """One part of a template.

    `part` is `fixed` with `minor`, `percent` with `bp`, `ratio` with `weight`, or `remainder`.
    """

    part: str
    scope_code: str
    category_code: str
    subcategory_code: str | None = None
    beneficiary_id: str | None = None
    tags: list[str] = Field(default_factory=list)
    minor: int | None = None
    bp: int | None = None
    weight: int | None = None


class TemplateView(View):
    """A saved split."""

    id: str
    name: str
    parts: list[TemplatePartView]


class TemplatePage(Page[TemplateView]):
    """One page of templates."""


class DraftPart(View):
    """A part that a template proposes for an amount."""

    scope_code: str
    category_code: str
    subcategory_code: str | None
    beneficiary_id: str | None
    tags: list[str]
    amount_minor: int
    note: str | None
    source: str


class SplitPreview(View):
    """The parts of one amount. They add up to it."""

    allocations: list[DraftPart]
