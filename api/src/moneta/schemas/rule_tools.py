"""Answers of the routes that try, check, suggest, copy, and bring in rules."""

from pydantic import Field

from moneta.schemas.base import Page, View
from moneta.schemas.rules import ActionView, MatchView
from moneta.schemas.templates import TemplatePartView
from moneta_contracts.errors import FieldError


class ValidView(View):
    """The draft can be saved. A draft that cannot is a problem response."""

    valid: bool


class TraceView(View):
    """Whether one rule matched, and the conditions that did not hold."""

    rule_id: str
    matched: bool
    failed: list[str]


class SyntheticTrace(View):
    """What a draft does with one invented line. The draft's own id is `draft`."""

    matched: bool
    decided: bool
    trace: list[TraceView]


class HeldPart(View):
    """A part as it is, or as the draft would write it."""

    scope_code: str
    category_code: str
    subcategory_code: str | None = None
    amount_minor: int
    source: str


class RuleName(View):
    """A rule that is named beside a line."""

    id: str
    name: str


class SampleLine(View):
    """A registered line that the draft matches.

    `shadowed_by` is the rule that decides before the draft. `would_shadow` says that the draft
    would decide before a later rule that matches too.
    """

    id: str
    description_norm: str
    amount_minor: int
    current: list[HeldPart]
    proposed: list[HeldPart]
    manual: bool
    scope_change: bool
    linked: bool
    shadowed_by: RuleName | None
    would_shadow: bool


class RuleTest(View):
    """What a draft would do.

    A test with one invented line answers only `ad_hoc`. A test of a period answers every other
    field; `truncated` says that the period has more lines than the test reads.
    """

    ad_hoc: SyntheticTrace | None = None
    matched_count: int = 0
    changes_count: int = 0
    pending_matched_count: int = 0
    truncated: bool = False
    sample: list[SampleLine] = Field(default_factory=list)
    next_cursor: str | None = None


class DraftView(View):
    """A prefilled rule. `several_parts` says that only the first part of a split was taken."""

    match: MatchView
    action: ActionView
    saved: bool
    several_parts: bool


class FindingDetail(View):
    """What a finding points at: rules, codes, or what people chose instead."""

    refs: list[str]


class FindingView(View):
    """One finding of the last check of the rules."""

    id: str
    rule_id: str
    code: str
    detail: FindingDetail
    ruleset_version: int


class FindingPage(Page[FindingView]):
    """One page of findings."""


class QueuedCheck(View):
    """The job that checks the rules."""

    job_id: str


class SuggestionView(View):
    """A rule that the confirmed lines or corrections of a merchant suggest."""

    id: str
    merchant_key: str
    sign: str
    support: int
    share_bp: int
    status: str
    snooze_until: str | None


class SuggestionPage(Page[SuggestionView]):
    """One page of open suggestions."""


class SuggestionState(View):
    """A suggestion after it was dismissed or put off."""

    status: str
    snooze_until: str | None


class CopiedGroup(View):
    """A group in an exported document."""

    name: str
    description: str | None
    sort: int
    enabled: bool


class CopiedRule(View):
    """A rule in an exported document. A condition names an account by its display name."""

    name: str
    description: str | None
    group: str | None
    priority: int | None
    enabled: bool
    match: MatchView
    action: ActionView


class CopiedTemplate(View):
    """A split template in an exported document."""

    name: str
    parts: list[TemplatePartView]


class CopiedAlias(View):
    """A merchant alias in an exported document."""

    pattern: str
    is_regex: bool
    canonical: str
    priority: int


class RulesDocument(View):
    """The ruleset without ids, so that another install can read it. It holds merchant names."""

    format: str
    schema_version: int
    exported_at: str
    groups: list[CopiedGroup]
    rules: list[CopiedRule]
    split_templates: list[CopiedTemplate]
    merchant_aliases: list[CopiedAlias]


class PlanStep(View):
    """What an import does with one entry: `create`, `skip`, `replace`, or `rename`."""

    op: str
    name: str
    source: str


class ImportPlan(View):
    """The steps of an import, by kind."""

    groups: list[PlanStep]
    templates: list[PlanStep]
    aliases: list[PlanStep]
    rules: list[PlanStep]


class ImportReport(View):
    """The plan, and what is wrong with the document. An import with an error writes nothing."""

    summary: ImportPlan
    errors: list[FieldError]
