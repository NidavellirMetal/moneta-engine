"""Answers of the ledger routes. Amounts are signed minor units, and a debit is negative."""

from datetime import date

from moneta.schemas.base import Page, View


class PartView(View):
    """One part of a registered line.

    `source` is `manual`, `rule`, `history`, `inherited`, `model`, `template`, or `legacy` today.
    `tags` holds tag ids.
    """

    id: str
    position: int
    amount_minor: int
    scope_id: str
    category_id: str
    subcategory_id: str | None
    beneficiary_id: str | None
    note: str | None
    source: str
    tags: list[str]


class TxnView(View):
    """One registered line, as a list shows it."""

    id: str
    account_id: str
    value_date: date
    merchant_key: str
    txn_type: str
    amount_minor: int
    currency: str
    notes: str | None
    confirmed_at: str
    confirmed_by: str
    description: str
    linked: bool
    allocations: list[PartView]


class TxnPage(Page[TxnView]):
    """One page, newest first, with the count and total of everything the filters match."""

    count: int
    total_minor: int


class LinkView(View):
    """A link between two lines, such as a fee and its purchase."""

    id: str
    from_txn_id: str
    to_txn_id: str
    link_type: str
    created_by: str


class EventView(View):
    """One change of the line. What changed is not told, because a note is personal."""

    id: int
    at: str
    user_id: str | None
    action: str


class TxnDetail(TxnView):
    """One registered line with its links and its history."""

    booking_date: date
    updated_at: str
    links: list[LinkView]
    audit: list[EventView]


class UpdatedView(View):
    """How many rows a change of several rows reached."""

    updated: int
