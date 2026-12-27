"""Hand-computed columns of the joint and member reports. No ledger is opened."""

from collections.abc import Sequence
from datetime import date
from uuid import UUID

from moneta.reports.columns import Column, Slice
from moneta.reports.present import (
    Frame,
    JointView,
    MemberView,
    Settlement,
    joint_document,
    member_document,
    ratio_bp,
)
from moneta.reports.settle import Party
from moneta.schemas.reports import (
    JointPeriod,
    JointReport,
    MemberPeriod,
    MemberReport,
    PartnerFigures,
)

_JAN = date(2099, 1, 1)
_AUG = date(2099, 8, 1)
_SHARES = ((date(2000, 1, 1), 5000), (date(2099, 8, 1), 2500))
_COLUMNS = (
    Column("casa", {"en": "House"}, "fixed", legacy=True, active=True),
    Column("varias", {"en": "Other"}, "discretionary", legacy=True, active=True),
    Column("saude", {"en": "Health"}, "fixed", legacy=False, active=True),
    Column("antiga", {"en": "Old"}, "fixed", legacy=True, active=False),
)
_PARTS = (
    Slice(_JAN, "joint", "expense", "casa", "fixed", True, -1000),
    Slice(_JAN, "joint", "expense", "saude", "fixed", False, -200),
    Slice(_JAN, "p2", "income", "receitas", "none", False, 3000),
    Slice(_JAN, "p2", "expense", "varias", "discretionary", True, -400),
    Slice(_AUG, "joint", "expense", "varias", "discretionary", True, -800),
    Slice(_AUG, "p2", "transfer", "transferencias", "none", False, 500),
    Slice(_AUG, "p2", "investment", "investimentos", "none", False, -700),
)
_PAIR = (
    Party(UUID(int=1), "Membro A", "p1"),
    Party(UUID(int=2), "Membro B", "p2"),
)


def test_each_month_uses_its_own_share() -> None:
    """Half of January and a quarter of August, for the partner and for the member."""
    joint = _joint("month")
    assert [_partner(period).share_minor for period in joint] == [600, 200]
    assert [period.share_minor for period in _alone("month")] == [600, 200]


def test_the_partner_block_adds_up() -> None:
    """Received, transferred, and own spending make the contribution."""
    january, august = _joint("month")
    figures = _partner(january)
    parts = figures.received_minor + figures.transferred_minor + figures.expenses_minor
    assert parts == figures.contribution_minor
    assert figures.model_dump() == {
        "received_minor": 3000,
        "transferred_minor": 0,
        "expenses_minor": -400,
        "contribution_minor": 2600,
        "share_minor": 600,
        "difference_minor": 2000,
    }
    assert _partner(august).contribution_minor == 500
    assert _partner(august).difference_minor == 300
    (year,) = _joint("year")
    assert _partner(year).difference_minor == 2300


def test_a_period_lists_every_active_category_in_order() -> None:
    """A category with no spending is zero. An archived one shows only with an amount."""
    january, _august = _joint("month")
    assert _amounts(january) == [("casa", 1000), ("varias", 0), ("saude", 200)]
    old = Slice(_JAN, "joint", "expense", "antiga", "fixed", True, -5)
    (year,) = _read((*_PARTS, old), _view("year")).periods
    assert _amounts(year)[-1] == ("antiga", 5)


def test_legacy_mode_leaves_out_what_the_old_sheet_omitted() -> None:
    """Health is neither a column nor part of the share."""
    (year,) = _joint("year", legacy=True)
    assert _amounts(year) == [("casa", 1000), ("varias", 800)]
    assert _partner(year).share_minor == 700


def test_joint_rates_compare_a_year_with_the_reference_income() -> None:
    """1200 fixed and 800 discretionary of a yearly 14000."""
    (year,) = _joint("year")
    assert (year.fixed_rate_bp, year.discretionary_rate_bp) == (857, 571)
    january, _august = _joint("month")
    assert january.fixed_rate_bp is None
    later = JointView(_frame("year"), ((date(2100, 1, 1), 14000),), None)
    (unknown,) = _read(_PARTS, later).periods
    assert unknown.fixed_rate_bp is None


def test_member_rates_compare_a_year_with_what_was_received() -> None:
    """Fixed is half of 1200, discretionary 400 and a quarter of 800, of 3500 received."""
    (year,) = _alone("year")
    assert (year.received_minor, year.invested_minor) == (3500, 700)
    assert (year.own_minor, year.expenses_minor) == (400, -1200)
    assert year.difference_minor == 2300
    assert (year.fixed_rate_bp, year.discretionary_rate_bp) == (1714, 1714)
    assert year.investment_rate_bp == 2000


def test_without_a_pair_there_is_no_settlement() -> None:
    """The joint spending is still reported."""
    report = _read(_PARTS, JointView(_frame("month"), (), None))
    assert report.settlement is None
    assert [period.partner for period in report.periods] == [None, None]


def test_the_settlement_names_both_adults() -> None:
    """The partner owes the payer a positive figure."""
    found = _read(_PARTS, _view("month")).settlement
    assert found is not None
    assert found.transfer_minor == 1234
    assert found.payer.display_name == "Membro A"
    assert found.partner.member_id == str(UUID(int=2))


def test_a_rate_needs_something_to_compare_with() -> None:
    """Zero and a negative base have no rate."""
    assert ratio_bp(10, 0) is None
    assert ratio_bp(10, -5) is None
    assert ratio_bp(-1, 3) == 3333


def _frame(group: str, *, legacy: bool = False) -> Frame:
    """Build the frame of a report.

    Returns:
        The frame, with nothing pending.
    """
    return Frame(legacy=legacy, group=group, pending=(0, 0), columns=_COLUMNS)


def _view(group: str, *, legacy: bool = False) -> JointView:
    """Build a joint view of the pair.

    Returns:
        The view.
    """
    settlement = Settlement(*_PAIR, _SHARES, 1234)
    return JointView(_frame(group, legacy=legacy), ((date(2000, 1, 1), 14000),), settlement)


def _member(group: str) -> MemberView:
    """Build the view of the second adult.

    Returns:
        The view.
    """
    return MemberView(_frame(group), "p2", _SHARES)


def _joint(group: str, *, legacy: bool = False) -> list[JointPeriod]:
    """Read the periods of the joint report.

    Returns:
        The periods.
    """
    return _read(_PARTS, _view(group, legacy=legacy)).periods


def _read(parts: Sequence[Slice], view: JointView) -> JointReport:
    """Read the joint report as its declared answer.

    Returns:
        The report.
    """
    return JointReport.model_validate(joint_document(parts, view))


def _alone(group: str) -> list[MemberPeriod]:
    """Read the periods of the second adult's report as its declared answer.

    Returns:
        The periods.
    """
    return MemberReport.model_validate(member_document(_PARTS, _member(group))).periods


def _partner(period: JointPeriod) -> PartnerFigures:
    """Read the partner block of a period.

    Returns:
        The figures.
    """
    assert period.partner is not None
    return period.partner


def _amounts(period: JointPeriod) -> list[tuple[str, int]]:
    """Read the columns of a period.

    Returns:
        Each code and its amount.
    """
    return [(item.code, item.amount_minor) for item in period.categories]
