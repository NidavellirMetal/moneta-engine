"""Answers of the upload and import routes."""

from moneta.schemas.base import Page, View


class Bands(View):
    """Pending rows by how sure their proposal is."""

    high: int
    medium: int
    low: int


class BalanceCheck(View):
    """The rows whose balance does not follow from the row before. The first fifty are named."""

    mismatch_count: int
    mismatch_rows: list[int]


class ImportView(View):
    """One upload. `status` is open, done, reverted, or failed.

    `balance` is null when the file holds no balances.
    """

    id: str
    account_id: str
    account_name: str
    file_name: str
    status: str
    created_at: str
    period_start: str | None
    period_end: str | None
    pending: int
    confirmed: int
    skipped: int
    lines: int
    possible_duplicates: int
    balance: BalanceCheck | None
    bands: Bands
    refresh_pending: bool


class ImportPage(Page[ImportView]):
    """One page of uploads, newest first."""


class UploadedView(View):
    """The batch that an upload staged. `status` is open."""

    id: str
    status: str
    pending: int
    skipped: int
    possible_duplicates: int


class RevertedImport(View):
    """A reverted batch, with what changed in other batches and lines."""

    id: str
    status: str
    unlinked_count: int
    reopened_count: int


class RefreshView(View):
    """How many pending rows will get a new proposal, and the job that does it."""

    updated: int
    job_id: str | None
