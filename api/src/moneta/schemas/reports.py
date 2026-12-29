"""Answers of the report routes."""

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


class CategoryAverage(CategoryAmount):
    """Spending of the month, beside the average of the twelve months before it."""

    average_minor: int


class CodeAmount(View):
    """Spending of one category code. A positive amount is money spent."""

    code: str
    amount_minor: int


class StackedMonth(View):
    """The income of a month and its spending by category. Categories at zero are left out."""

    period: str
    income_minor: int
    categories: list[CodeAmount]


class RecentImport(View):
    """An upload, by its state and time."""

    id: str
    status: str
    created_at: str


class MerchantAmount(View):
    """Spending at one merchant."""

    merchant_key: str
    amount_minor: int


class DashboardReport(View):
    """One month.

    `transfer_minor` is null when no two adults settle, or when no one of them pays the joint bills.
    """

    month: str
    income_minor: int
    expenses_minor: int
    savings_minor: int
    savings_rate_bp: int
    invested_minor: int
    cashback_minor: int
    pending: PendingView
    categories: list[CategoryAverage]
    months: list[StackedMonth]
    transfer_minor: int | None
    unexplained_cash_minor: int
    imports: list[RecentImport]
    merchants: list[MerchantAmount]


class YearTotal(View):
    """The spending of one year."""

    year: int
    total_minor: int
    categories: list[CategoryAmount]


class AnnualReport(View):
    """Every year that has spending, oldest first."""

    pending: PendingView
    years: list[YearTotal]


class TrendPoint(View):
    """Spending of one month. A month without lines is zero."""

    period: str
    amount_minor: int


class TrendReport(View):
    """A monthly series, oldest first."""

    pending: PendingView
    points: list[TrendPoint]


class TagTotal(View):
    """The spending under one tag, and its first and last value date."""

    name: str
    kind: str
    total_minor: int
    first: str
    last: str


class TagReport(View):
    """Every tag used in the period."""

    pending: PendingView
    tags: list[TagTotal]


class BeneficiaryTotal(View):
    """What was spent on one member of the household. A refund lowers it."""

    member_id: str
    display_name: str
    total_minor: int


class BeneficiaryReport(View):
    """Every member that a line of the period was for, the largest total first."""

    pending: PendingView
    beneficiaries: list[BeneficiaryTotal]


class CashbackStatement(View):
    """The cashback of one statement. The estimate uses the rate of the programme."""

    id: str
    period: str
    eligible_minor: int
    reported_minor: int
    estimated_minor: int
    difference_minor: int


class CashbackMonth(View):
    """The cashback of one month."""

    period: str
    reported_minor: int
    estimated_minor: int


class CashbackReport(View):
    """One programme for one year."""

    program: str
    year: int
    pending: PendingView
    statements: list[CashbackStatement]
    months: list[CashbackMonth]
    cumulative_minor: int


class CashMonth(View):
    """Withdrawals of a month, what was recorded, and what nobody explained."""

    period: str
    withdrawals_minor: int
    recorded_minor: int
    unexplained_minor: int


class CashLine(View):
    """One line of a cash account."""

    value_date: str
    merchant_key: str
    amount_minor: int


class CashReport(View):
    """Cash month by month, and its lines."""

    pending: PendingView
    months: list[CashMonth]
    lines: list[CashLine]


class CardStatement(View):
    """Whether the debit of a statement was found and has its amount.

    `status` is `missing_statement`, `amount_mismatch`, or `reconciled` today.
    """

    id: str
    status: str
    difference_minor: int
    amount_debited_minor: int


class CardReport(View):
    """Every statement and its debit."""

    pending: PendingView
    statements: list[CardStatement]
