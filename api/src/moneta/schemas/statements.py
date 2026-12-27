"""Answers of the card statement routes. Amounts are minor units."""

from datetime import date
from typing import Literal

from moneta.schemas.base import Page, View

StatementStatus = Literal["missing_debit", "debit_mismatch", "lines_missing", "reconciled"]


class StatementView(View):
    """One card statement and how far it is covered.

    `amount_debited_minor` is positive. A bank line is negative. `lines_minor` adds the
    registered purchases, and `lines_difference_minor` is every registered line of the file
    minus what the statement prints, so zero means that nothing is missing.
    `debit_difference_minor` is the debit minus the amount debited, without their signs.
    """

    id: str
    account_id: str
    account_name: str
    batch_id: str | None
    period_start: date
    period_end: date
    statement_date: date
    due_date: date | None
    previous_balance_minor: int
    purchases_minor: int
    payments_minor: int
    new_balance_minor: int
    amount_debited_minor: int
    cashback_reported_minor: int | None
    settlement_txn_id: str | None
    status: StatementStatus
    debit_difference_minor: int | None
    lines_minor: int
    lines_difference_minor: int
    line_count: int
    pending_count: int
    pending_minor: int


class StatementPage(Page[StatementView]):
    """One page of statements, newest first."""


class StatementLine(View):
    """A registered line that the file of a statement prints."""

    txn_id: str
    booking_date: date
    value_date: date
    description: str
    merchant_key: str
    amount_minor: int
    cashback_minor: int | None


class DebitView(View):
    """The bank line that pays a statement."""

    txn_id: str
    account_id: str
    account_name: str
    value_date: date
    merchant_key: str
    amount_minor: int


class StatementDetail(StatementView):
    """A statement with its lines and its debit."""

    lines: list[StatementLine]
    debit: DebitView | None
