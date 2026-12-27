"""Why a registered line was proposed as it is."""

from moneta.schemas.base import View
from moneta.schemas.rule_tools import TraceView
from moneta.schemas.rules import ActionView


class DecidingRule(View):
    """The rule that decides the line today, and how each rule before it did."""

    id: str
    version: int | None
    tag_rules: list[str]
    tags: list[str]
    trace: list[TraceView]


class InactiveRule(View):
    """A rule that is off or archived and would match."""

    id: str
    name: str
    archived: bool


class HistoryShare(View):
    """How many earlier lines of the merchant agree. `share` is a decimal between 0 and 1."""

    count: int
    share: str


class ModelGuess(View):
    """What the model saw: its three best scopes and labels, as pairs of a code and a decimal probability."""

    version: str | None
    scopes: list[list[str]]
    labels: list[list[str]]


class ExplainView(View):
    """The step that decided, and what each step says about the line.

    `step` is `manual`, `linker`, `rule`, `history`, `model`, `fallback`, `legacy`, or `none`
    today. `stale_rule_version` says that the rule changed since it labelled the line, and
    `current` is what the rules would propose now.
    """

    step: str | None
    linker: str | None
    history: HistoryShare | None
    model: ModelGuess | None
    rule: DecidingRule | None
    inactive_higher: list[InactiveRule]
    stale_rule_version: bool
    current: ActionView | None
