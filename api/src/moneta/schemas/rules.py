"""Answers of the rule, group, and history routes."""

from typing import Annotated, Literal

from pydantic import Field

from moneta.schemas.base import Page, View


class MatchView(View):
    """One node of a condition tree: a group of nodes, or a field with its operator.

    A node has one of `all`, `any`, `not`, or `field`.
    """

    all: list["MatchView"] = Field(default_factory=list)
    any: list["MatchView"] = Field(default_factory=list)
    negated: "MatchView | None" = Field(default=None, alias="not")
    field: str | None = None
    op: str | None = None
    value: str | int | list[str | int] | None = None


class ClassifyView(View):
    """An action that gives a scope and a category."""

    type: Literal["classify"]
    scope_code: str | None = None
    category_code: str
    subcategory_code: str | None = None
    beneficiary_id: str | None = None
    tags: list[str] = Field(default_factory=list)


class SplitView(View):
    """An action that applies a split template."""

    type: Literal["split"]
    template_id: str


class TagView(View):
    """An action that adds tags and decides nothing else."""

    type: Literal["tag"]
    tags: list[str]


ActionView = Annotated[ClassifyView | SplitView | TagView, Field(discriminator="type")]


class RuleSnapshot(View):
    """What a revision keeps of a rule. `priority` is null when the rule is archived.

    `origin` is `manual`, `from_transaction`, `suggestion`, or `imported` today.
    """

    name: str
    description: str | None
    group_id: str | None
    priority: int | None
    enabled: bool
    match: MatchView
    action: ActionView
    origin: str
    archived_at: str | None


class RuleCounters(View):
    """How often people kept or changed what the rule proposed."""

    hits_total: int
    hits_30d: int
    overridden_total: int


class RuleView(RuleSnapshot):
    """One rule. `ruleset_version` is also the ETag."""

    id: str
    version: int
    ruleset_version: int
    stats: RuleCounters
    lint_codes: list[str]


class RulePage(Page[RuleView]):
    """One page of rules."""


class RevisionView(View):
    """One version of a rule, and which fields it changed."""

    version: int
    changed_by: str
    changed_at: str
    change_note: str | None
    changed_fields: list[str]
    snapshot: RuleSnapshot


class RevisionList(View):
    """Every version of a rule, oldest first."""

    items: list[RevisionView]


class GroupView(View):
    """A folder of rules. Its switch covers every rule in it."""

    id: str
    name: str
    description: str | None
    sort: int
    enabled: bool


class GroupPage(Page[GroupView]):
    """One page of groups."""
