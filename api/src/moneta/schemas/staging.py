"""Answers of the review inbox routes.

The stored documents of a row differ by the release that staged it, so a key of `parsed`,
`proposal`, or `explanation` that was not stored is absent from the answer. A `parsed` or
`proposal` document with a value of another type is sent as it is stored, so that a person can
still see the row and skip or correct it.
"""

from typing import Annotated

from pydantic import ConfigDict, Field

from moneta.schemas.base import Json, Page, View
from moneta.schemas.imports import Bands


class StoredView(View):
    """A stored document. No value is converted: `"5"` is not the number 5."""

    model_config = ConfigDict(strict=True)


class ParsedView(StoredView):
    """The line as the file gave it, and as it was normalised."""

    booking_date: str | None = None
    value_date: str | None = None
    description: str | None = None
    description_norm: str | None = None
    merchant_key: str | None = None
    txn_type: str | None = None
    amount_minor: int | None = None
    currency: str | None = None
    balance_after_minor: int | None = None
    cashback_minor: int | None = None
    original_amount_minor: int | None = None
    original_currency: str | None = None
    fx_rate: str | None = None


class ProposedPart(StoredView):
    """One part that a confirmation would register.

    `scope_code` is null while a person has to choose it. `source` is rule, history, model,
    manual, legacy, inherited, template, or fallback.
    """

    scope_code: str | None
    category_code: str
    subcategory_code: str | None = None
    beneficiary_id: str | None = None
    tags: list[str] = []
    amount_minor: int
    note: str | None = None
    source: str


class LinkRef(StoredView):
    """The other end of a proposed link. `type` names the kind of link."""

    type: str
    statement_id: str | None = None
    parent_row_id: str | None = None
    parent_txn_id: str | None = None


class ProposalView(StoredView):
    """What the inbox proposes for a row.

    `source` names what decided, `band` is high, medium, or low, and `unresolved` is
    scope_required while the account has no scope to give.
    """

    allocations: list[ProposedPart] = []
    source: str | None = None
    hash: str | None = None
    confidence: str | None = None
    band: str | None = None
    default_scope: bool | None = None
    possible_duplicate_of: str | None = None
    needs_split_hint: bool | None = None
    unresolved: str | None = None
    link: LinkRef | None = None


# The declared shape, or else the stored object. The shape is tried first.
type StoredParsed = Annotated[ParsedView | dict[str, Json], Field(union_mode="left_to_right")]
type StoredProposal = Annotated[ProposalView | dict[str, Json], Field(union_mode="left_to_right")]


class HistorySeen(View):
    """The confirmed lines of the merchant that the proposal was read from."""

    count: int
    share: str


class ModelSeen(View):
    """The best guesses of the classifier. Each is a code and its share, as two texts."""

    scopes: list[list[str]]
    labels: list[list[str]]


class ExplanationView(View):
    """Why a row was proposed. `step` names what decided, or manual after an edit."""

    step: str | None = None
    model_version: str | None = None
    band: str | None = None
    default_scope: bool | None = None
    linker: str | None = None
    tag_rules: list[str] = []
    notes: list[str] = []
    rule_id: str | None = None
    rule_version: int | None = None
    rule_name: str | None = None
    history: HistorySeen | None = None
    model: ModelSeen | None = None
    history_capped: bool | None = None


class RowView(View):
    """One staged line. `status` is pending, confirmed, or skipped."""

    id: str
    batch_id: str
    row_no: int
    status: str
    skip_reason: str | None
    group_id: str | None
    parsed: StoredParsed
    proposal: StoredProposal | None
    proposal_hash: str | None
    confidence_band: str | None
    edited: bool
    explanation: ExplanationView | None


class EditedRowView(RowView):
    """An edited line, and the conversion fees that took over its labels."""

    followed: list[RowView]


class RowPage(Page[RowView]):
    """One page of the inbox."""


class PendingBatch(View):
    """The pending rows of one batch."""

    batch_id: str
    count: int
    total_minor: int
    bands: Bands
    refresh_pending: bool


class ScopeCount(View):
    """The pending parts that propose one scope."""

    scope_code: str
    count: int
    total_minor: int


class MonthCount(View):
    """The pending rows of one month, as `YYYY-MM`."""

    month: str
    count: int
    total_minor: int


class SummaryView(View):
    """The pending rows, counted by batch, scope, and month."""

    batches: list[PendingBatch]
    bands: Bands
    refresh_pending: bool
    scopes: list[ScopeCount]
    months: list[MonthCount]


class SkippedView(View):
    """How many rows were set aside. `status` is skipped."""

    status: str
    count: int


class ConfirmedView(View):
    """The lines that a confirmation registered. `status` is confirmed."""

    status: str
    txn_ids: list[str]
