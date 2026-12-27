"""Hand-computed columns of the joint and member reports. No ledger is opened."""

from datetime import date
from uuid import UUID

from json_support import documents, nested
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
    assert [_partner(period)["share_minor"] for period in joint] == [600, 200]
    member = documents(member_document(_PARTS, _member("month"))["periods"])
    assert [period["share_minor"] for period in member] == [600, 200]


def test_the_partner_block_adds_up() -> None:
    """Received, transferred, and own spending make the contribution."""
    january, august = _joint("month")
    assert _partner(january) == {
        "received_minor": 3000,
        "transferred_minor": 0,
        "expenses_minor": -400,
        "contribution_minor": 2600,
        "share_minor": 600,
        "difference_minor": 2000,
    }
    assert _partner(august)["contribution_minor"] == 500
    assert _partner(august)["difference_minor"] == 300
    (year,) = _joint("year")
    assert _partner(year)["difference_minor"] == 2300


def test_a_period_lists_every_active_category_in_order() -> None:
    """A category with no spending is zero. An archived one shows only with an amount."""
    january, _august = _joint("month")
    assert _amounts(january) == [("casa", 1000), ("varias", 0), ("saude", 200)]
    old = Slice(_JAN, "joint", "expense", "antiga", "fixed", True, -5)
    document = joint_document((*_PARTS, old), _view("year"))
    (year,) = documents(document["periods"])
    assert _amounts(year)[-1] == ("antiga", 5)


def test_legacy_mode_leaves_out_what_the_old_sheet_omitted() -> None:
    """Health is neither a column nor part of the share."""
    (year,) = _joint("year", legacy=True)
    assert _amounts(year) == [("casa", 1000), ("varias", 800)]
    assert _partner(year)["share_minor"] == 700


def test_joint_rates_compare_a_year_with_the_reference_income() -> None:
    """1200 fixed and 800 discretionary of a yearly 14000."""
    (year,) = _joint("year")
    assert (year["fixed_rate_bp"], year["discretionary_rate_bp"]) == (857, 571)
    january, _august = _joint("month")
    assert january["fixed_rate_bp"] is None
    later = JointView(_frame("year"), ((date(2100, 1, 1), 14000),), None)
    (unknown,) = documents(joint_document(_PARTS, later)["periods"])
    assert unknown["fixed_rate_bp"] is None


def test_member_rates_compare_a_year_with_what_was_received() -> None:
    """Fixed is half of 1200, discretionary 400 and a quarter of 800, of 3500 received."""
    (year,) = documents(member_document(_PARTS, _member("year"))["periods"])
    assert (year["received_minor"], year["invested_minor"]) == (3500, 700)
    assert (year["own_minor"], year["expenses_minor"]) == (400, -1200)
    assert year["difference_minor"] == 2300
    rates = ("fixed_rate_bp", "discretionary_rate_bp", "investment_rate_bp")
    assert [year[name] for name in rates] == [1714, 1714, 2000]


def test_without_a_pair_there_is_no_settlement() -> None:
    """The joint spending is still reported."""
    document = joint_document(_PARTS, JointView(_frame("month"), (), None))
    assert document["settlement"] is None
    periods = documents(document["periods"])
    assert [period["partner"] for period in periods] == [None, None]


def test_the_settlement_names_both_adults() -> None:
    """The partner owes the payer a positive figure."""
    found = nested(joint_document(_PARTS, _view("month"))["settlement"])
    assert found["transfer_minor"] == 1234
    assert nested(found["payer"])["display_name"] == "Membro A"
    assert nested(found["partner"])["member_id"] == str(UUID(int=2))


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


def _joint(group: str, *, legacy: bool = False) -> list[dict[str, object]]:
    """Read the periods of the joint report.

    Returns:
        The periods.
    """
    return list(documents(joint_document(_PARTS, _view(group, legacy=legacy))["periods"]))


def _partner(period: dict[str, object]) -> dict[str, object]:
    """Read the partner block of a period.

    Returns:
        The figures.
    """
    return nested(period["partner"])


def _amounts(period: dict[str, object]) -> list[tuple[object, object]]:
    """Read the columns of a period.

    Returns:
        Each code and its amount.
    """
    return [(item["code"], item["amount_minor"]) for item in documents(period["categories"])]
