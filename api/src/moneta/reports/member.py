"""One adult's month, including that adult's share of joint spending."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from moneta.reports.columns import Slice, add_up, by_category
from moneta.reports.joint import kept
from moneta.reports.months import month_end
from moneta.reports.shares import Dated, in_force, monthly_shares

_WHOLE = 10_000
_PERSONAL = frozenset({"income", "transfer", "expense", "investment"})


@dataclass(frozen=True)
class MemberMonth:
    """The month of one personal scope. Spending and investments are positive.

    `share` is the adult's part of the joint spending, in whole minor units.
    """

    month: date
    scope: str
    received: int
    invested: int
    categories: dict[str, int]
    joint: dict[str, int]
    share_bp: int
    share: int

    @property
    def own(self) -> int:
        """What the adult spent alone."""
        return sum(self.categories.values())

    @property
    def expenses(self) -> int:
        """Own spending and the joint share, as a negative amount."""
        return -(self.own + self.share)

    @property
    def difference(self) -> int:
        """What was received, less everything spent."""
        return self.received + self.expenses

    def burden(self, codes: frozenset[str]) -> int:
        """Add own and joint spending of some categories.

        Returns:
            Ten-thousandths of a minor unit, so the joint share is not rounded.
        """
        own = sum(amount for code, amount in self.categories.items() if code in codes)
        joint = sum(amount for code, amount in self.joint.items() if code in codes)
        return own * _WHOLE + joint * self.share_bp


def _own(
    parts: Sequence[Slice], scope: str
) -> tuple[dict[tuple[date, str], int], dict[date, dict[str, int]]]:
    """Add up what one personal scope holds.

    Returns:
        The amounts by month and kind, and the spending by month and category.
    """
    own = tuple(part for part in parts if part.scope == scope and part.kind in _PERSONAL)
    return add_up(own), by_category(part for part in own if part.kind == "expense")


def member_months(
    parts: Sequence[Slice],
    scope: str,
    shares: Dated,
    *,
    legacy: bool,
) -> tuple[MemberMonth, ...]:
    """Build one row for each month this scope, or the joint total, touches.

    Args:
        parts: The confirmed parts of the period.
        scope: The personal scope of the adult.
        shares: The joint shares of that adult. Each month uses the one in force at its end.
        legacy: Whether to leave out the joint columns the old sheet omitted.

    Returns:
        The months, oldest first.
    """
    sums, spent = _own(parts, scope)
    joint = by_category(part for part in parts if kept(part, legacy=legacy))
    totals = {month: sum(amounts.values()) for month, amounts in joint.items()}
    parts_of = monthly_shares(totals, shares)
    months = sorted({month for month, _kind in sums} | joint.keys())
    return tuple(
        MemberMonth(
            month,
            scope,
            sums.get((month, "income"), 0) + sums.get((month, "transfer"), 0),
            -sums.get((month, "investment"), 0),
            spent.get(month, {}),
            joint.get(month, {}),
            in_force(shares, month_end(month)),
            parts_of.get(month, 0),
        )
        for month in months
    )
