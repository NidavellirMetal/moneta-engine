"""Answers of the cashback routes. Amounts are minor units, rates are basis points."""

from datetime import date

from moneta.schemas.base import Page, View


class ProgramView(View):
    """A cashback programme."""

    id: str
    code: str
    name: str
    active: bool
    default_rate_bp: int | None
    account_id: str | None


class ProgramPage(Page[ProgramView]):
    """One page of programmes."""


class EntryView(View):
    """One amount of cashback. `source` is `estimated`, `statement`, or `legacy`."""

    id: str
    program_id: str
    program_code: str
    entry_date: date
    merchant: str
    base_minor: int
    cashback_minor: int
    rate_bp: int | None
    source: str
    txn_id: str | None
    statement_id: str | None


class EntryPage(Page[EntryView]):
    """One page of entries, newest first."""
