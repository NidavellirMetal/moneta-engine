"""Answers of the joint and member reports."""

from moneta.schemas.base import View


class PendingView(View):
    """Rows of the period that wait for a person. They are not in the totals."""

    count: int
    total_minor: int


class CategoryAmount(View):
    """Spending in one category. A positive amount is money spent."""

    code: str
    label: dict[str, str]
    amount_minor: int


class PartnerFigures(View):
    """What the partner brought in, and the partner's part of the joint spending.

    `expenses_minor` is negative. The contribution adds the first three figures, and the
    difference is the contribution less the share.
    """

    received_minor: int
    transferred_minor: int
    expenses_minor: int
    contribution_minor: int
    share_minor: int
    difference_minor: int


class JointPeriod(View):
    """Joint spending of a month, a semester, or a year.

    `partner` is null when no two adults settle. A rate is in basis points of the reference income
    of a year, and null in a shorter group or without a reference income.
    """

    period: str
    categories: list[CategoryAmount]
    total_minor: int
    partner: PartnerFigures | None
    fixed_rate_bp: int | None
    discretionary_rate_bp: int | None


class PartyView(View):
    """An adult who settles the joint spending."""

    member_id: str
    display_name: str


class SettlementView(View):
    """What the partner owes the payer at the end of the period, since the first line.

    A negative figure means that the payer owes the partner.
    """

    payer: PartyView
    partner: PartyView
    transfer_minor: int


class JointReport(View):
    """The joint report. `settlement` is null when no two adults settle."""

    mode: str
    group: str
    pending: PendingView
    periods: list[JointPeriod]
    settlement: SettlementView | None


class MemberPeriod(View):
    """One adult's month, semester, or year.

    `categories` and `own_minor` are what the adult spent alone, `share_minor` the part of the
    joint spending, and `expenses_minor` both, as a negative amount. A rate is in basis points of
    what the adult received in a year, and null in a shorter group or when nothing was received.
    """

    period: str
    received_minor: int
    invested_minor: int
    categories: list[CategoryAmount]
    own_minor: int
    share_minor: int
    expenses_minor: int
    difference_minor: int
    fixed_rate_bp: int | None
    discretionary_rate_bp: int | None
    investment_rate_bp: int | None


class MemberReport(View):
    """The report of one adult."""

    mode: str
    group: str
    pending: PendingView
    periods: list[MemberPeriod]
