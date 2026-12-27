"""What the second adult brings to a joint month. Nothing is stored."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from moneta.reports.columns import Slice, add_up
from moneta.reports.joint import joint_months
from moneta.reports.months import month_end
from moneta.reports.shares import Dated, in_force

_WHOLE = 10_000
_PERSONAL = frozenset({"income", "transfer", "expense"})


@dataclass(frozen=True)
class PartnerMonth:
    """One month of the second adult. Own expenses are negative."""

    month: date
    received: int
    transferred: int
    expenses: int
    share: int

    @property
    def contribution(self) -> int:
        """What the adult brought in, less what the adult spent alone."""
        return self.received + self.transferred + self.expenses

    @property
    def difference(self) -> int:
        """The contribution, less the adult's share of the joint spending."""
        return self.contribution - self.share


def partner_months(
    parts: Sequence[Slice],
    scope: str,
    shares: Dated,
    *,
    legacy: bool,
) -> tuple[PartnerMonth, ...]:
    """Build one row for each month with joint spending or personal activity.

    Args:
        parts: The confirmed parts of the period.
        scope: The personal scope of the second adult.
        shares: The joint shares of that adult. Each month uses the one in force at its end.
        legacy: Whether to leave out what the old sheet omitted.

    Returns:
        The months, oldest first.
    """
    joint = {row.month: row.total for row in joint_months(parts, legacy=legacy)}
    own = add_up(part for part in parts if part.scope == scope and part.kind in _PERSONAL)
    months = sorted(joint.keys() | {month for month, _kind in own})
    return tuple(
        PartnerMonth(
            month,
            own.get((month, "income"), 0),
            own.get((month, "transfer"), 0),
            own.get((month, "expense"), 0),
            joint.get(month, 0) * in_force(shares, month_end(month)) // _WHOLE,
        )
        for month in months
    )
