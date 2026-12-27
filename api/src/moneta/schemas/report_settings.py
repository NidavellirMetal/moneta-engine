"""Answers of the routes that hold what the reports read beside the ledger."""

from moneta.schemas.base import Page, View


class IncomeView(View):
    """A reference income, from a date until the next one."""

    label: str
    monthly_minor: int
    months_per_year: int
    valid_from: str


class IncomeList(View):
    """Every reference income, oldest first."""

    items: list[IncomeView]


class AdjustmentView(View):
    """An amount the payer owes the payee, outside the ledger. It is a debt, not a payment."""

    id: str
    entry_date: str
    label: str
    amount_minor: int
    payer_member_id: str
    payee_member_id: str


class AdjustmentPage(Page[AdjustmentView]):
    """One page of adjustments, newest first."""


class SavedView(View):
    """A name for the filters of a list."""

    name: str
    page: str
    query: str


class SavedViewList(View):
    """The saved views of the signed-in user, in their order."""

    items: list[SavedView]
