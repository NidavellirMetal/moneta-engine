"""Hand-computed report figures. No ledger is opened."""

from datetime import date
from uuid import uuid4

from moneta.reports.cashmath import card_status, cashback_gap, estimate, unexplained
from moneta.reports.columns import Slice
from moneta.reports.export_csv import _label, _money, format_money
from moneta.reports.figures import rate_bp
from moneta.reports.member import member_months
from moneta.reports.months import parse_month, span_ok, year_ok
from moneta.reports.partner import partner_months
from moneta.reports.settle import _add, pair_of, transfer_minor
from moneta.reports.shares import in_force

_MONTH = date(2099, 5, 1)


def test_rates_and_months_reject_a_bad_value() -> None:
    """A zero income has no rate, and a month outside the ledger years is refused."""
    assert rate_bp(3000, 0) == 0
    assert rate_bp(3000, 5000) == 6000
    assert parse_month("2099-04") == date(2099, 4, 1)
    assert parse_month("2099-13") is None
    assert parse_month("nope") is None
    assert year_ok(1999) is False
    assert span_ok(date(2099, 4, 2), date(2099, 4, 1)) is False


def test_a_long_period_is_refused_and_a_short_one_is_kept() -> None:
    """Ten years is the longest series."""
    assert span_ok(date(2000, 1, 1), date(2010, 1, 1)) is True
    assert span_ok(date(2000, 1, 1), date(2010, 2, 1)) is False


def test_cashback_cash_and_card_differences() -> None:
    """Estimates, unexplained cash, and the three card statuses."""
    assert estimate(-10000, None) == 0
    assert estimate(-10000, 300) == 300
    assert cashback_gap(250, 300) == -50
    assert unexplained(1500, 300) == 1200
    assert card_status(10000, None) == ("missing_statement", 10000)
    assert card_status(10000, -10000) == ("reconciled", 0)
    assert card_status(10000, -9000) == ("amount_mismatch", -1000)


def test_money_and_labels_format_both_dialects() -> None:
    """A minor amount keeps two decimal places, and a label falls back."""
    assert format_money(-3000, ".") == "-30.00"
    assert format_money(3000, ",") == "30,00"
    assert _money(True, ".") == ""
    assert _label({"en": "House", "pt-PT": "Casa"}, "en") == "House"
    assert _label({"pt-PT": "Casa"}, "en") == "Casa"
    assert _label("Casa", "en") == ""
    assert _label({}, "pt-PT") == ""


def test_a_pair_needs_two_adults_and_one_payer() -> None:
    """The payer comes first, whatever the order of the rows."""
    first, second = uuid4(), uuid4()
    assert pair_of(()) is None
    assert pair_of(((first, True),)) is None
    assert pair_of(((first, False), (second, True), (first, False))) == (second, first)
    assert pair_of(((first, False), (second, False))) is None
    assert pair_of(((first, True), (second, True))) is None
    assert pair_of(((first, True), (second, False), (uuid4(), False))) is None


def test_a_share_starts_on_its_date() -> None:
    """Each month uses the last share that has started."""
    assert in_force(((date(2099, 6, 1), 5000),), date(2099, 5, 31)) == 0
    later = ((date(2099, 5, 1), 2500), (date(2099, 5, 20), 5000))
    assert in_force(later, date(2099, 5, 31)) == 5000


def test_one_month_subtracts_the_joint_share() -> None:
    """Income and transfers, minus own spending, minus half the joint total."""
    shares = ((date(2099, 5, 1), 5000),)
    may, june = partner_months(_parts(), "p1", shares, legacy=False)
    assert (may.received, may.transferred, may.expenses) == (800, 200, -300)
    assert (may.contribution, may.share, may.difference) == (700, 500, 200)
    assert (june.contribution, june.share, june.difference) == (0, 25, -25)
    assert transfer_minor(200, 100, 40) == -140


def test_half_a_cent_is_not_lost_each_month() -> None:
    """Half of 1.01 in four months is 2.02, not four times 0.50."""
    parts = tuple(
        Slice(date(2099, month, 1), "joint", "expense", "casa", "fixed", True, -101)
        for month in range(1, 5)
    )
    shares = ((date(2099, 1, 1), 5000),)
    partner = partner_months(parts, "p1", shares, legacy=False)
    member = member_months(parts, "p1", shares, legacy=False)
    assert [row.share for row in partner] == [50, 51, 50, 51]
    assert [row.share for row in member] == [50, 51, 50, 51]


def test_an_adjustment_counts_only_between_the_pair() -> None:
    """Each direction adds, and a non-amount is ignored."""
    first, second = uuid4(), uuid4()
    assert _add((second, first, 100), (first, second), (0, 0)) == (100, 0)
    assert _add((first, second, 40), (first, second), (100, 0)) == (100, 40)
    assert _add((second, first, True), (first, second), (1, 2)) == (1, 2)
    assert _add((uuid4(), uuid4(), 5), (first, second), (1, 2)) == (1, 2)


def _parts() -> tuple[Slice, ...]:
    """A month with income, a transfer, own spending, and a joint expense.

    Returns:
        The slices. One later month must not change the May figure.
    """
    return (
        Slice(_MONTH, "p1", "income", "receitas", "none", False, 800),
        Slice(_MONTH, "p1", "transfer", "transferencias", "none", False, 200),
        Slice(_MONTH, "p1", "expense", "varias", "discretionary", False, -300),
        Slice(_MONTH, "joint", "expense", "casa", "fixed", True, -1000),
        Slice(date(2099, 6, 1), "joint", "expense", "casa", "fixed", True, -50),
    )
