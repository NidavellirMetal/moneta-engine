"""Answers of the tag, merchant-alias, import-profile, and legacy-label routes."""

from moneta.schemas.base import Json, Page, View


class TagView(View):
    """A free-form tag. `kind` is trip, event, project, or other."""

    id: str
    name: str
    kind: str


class TagPage(Page[TagView]):
    """One page of tags."""


class AliasView(View):
    """A merchant rewrite. A higher `priority` is tried first."""

    id: str
    pattern: str
    is_regex: bool
    canonical: str
    priority: int


class AliasPage(Page[AliasView]):
    """One page of merchant aliases."""


class ProfileView(View):
    """A saved parser. The keys of `options` depend on `parser`."""

    id: str
    code: str
    name: str
    parser: str
    options: dict[str, Json]
    account_id: str | None


class ProfilePage(Page[ProfileView]):
    """One page of import profiles."""


class LegacyView(View):
    """A label of the legacy workbook, and what it maps to."""

    id: str
    legacy_category: str
    legacy_label: str
    subcategory_id: str | None
    tag_ids: list[str]
    applied: bool


class LegacyPage(Page[LegacyView]):
    """One page of legacy mappings."""


class AppliedView(View):
    """How many legacy mappings were marked as applied."""

    applied: int
