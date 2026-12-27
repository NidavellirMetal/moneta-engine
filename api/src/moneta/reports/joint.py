"""Joint monthly category totals. Nothing is stored."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from moneta.reports.columns import Slice, by_category


@dataclass(frozen=True)
class JointMonth:
    """Spending by category for one month. Amounts are positive."""

    month: date
    categories: tuple[tuple[str, int], ...]
    total: int


def joint_months(parts: Sequence[Slice], *, legacy: bool) -> tuple[JointMonth, ...]:
    """Add joint expense parts, dropping columns the old sheet omitted.

    Returns:
        One month for each month that still has a column, oldest first.
    """
    spent = by_category(part for part in parts if kept(part, legacy=legacy))
    return tuple(
        JointMonth(month, tuple(sorted(spent[month].items())), sum(spent[month].values()))
        for month in sorted(spent)
    )


def kept(part: Slice, *, legacy: bool) -> bool:
    """Return whether this part is a joint expense column in this mode."""
    if part.scope != "joint" or part.kind != "expense":
        return False
    return not (legacy and not part.legacy)
