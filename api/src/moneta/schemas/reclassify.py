"""Answers of the reclassify preview routes."""

from moneta.schemas.base import Page, View


class RunCounts(View):
    """How the lines of the window sit against a preview.

    `skipped_modified` appears once the apply job has run.
    """

    would_change: int = 0
    scope_changes: int = 0
    unchanged: int = 0
    skipped_manual: int = 0
    skipped_linked: int = 0
    skipped_modified: int = 0


class RunView(View):
    """One preview.

    `kind` is rule or ruleset. `status` is previewed, applying, applied, reverted, stale, or
    failed.
    """

    id: str
    kind: str
    status: str
    result_hash: str
    counts: RunCounts
    ruleset_version: int
    rule_id: str | None


class RunPage(Page[RunView]):
    """One page of previews."""


class RunPart(View):
    """One part of a line, as it was copied. A key that was not copied is absent."""

    id: str | None = None
    amount_minor: int
    scope_code: str
    category_code: str
    subcategory_code: str
    source: str
    tags: list[str] = []
    note: str | None = None
    beneficiary_id: str | None = None
    confidence: str | None = None
    rule_id: str | None = None
    rule_version: int | None = None
    model_version: str | None = None


class BeforeParts(View):
    """The parts of a line when it was previewed."""

    parts: list[RunPart] = []


class AfterParts(BeforeParts):
    """The parts that the preview proposes."""

    scope_change: bool = False


class RunItem(View):
    """One line that a preview would change."""

    txn_id: str
    before: BeforeParts
    after: AfterParts
    applied: bool
    scope_change: bool


class RunItemPage(Page[RunItem]):
    """One page of the lines of a preview."""


class WrittenView(View):
    """Nothing was queued: the preview was applied before, or no line was accepted."""

    status: str
    written: int


class QueuedRunView(RunView):
    """The preview whose accepted lines wait for the job."""

    job_id: str
    written: int


class RevertedView(View):
    """How many lines were restored, and how many were left as a person had edited them."""

    reverted: int
    skipped_modified: int
