"""One allocation fact the monthly reports can add up."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Slice:
    """A signed amount already placed in a month, scope, and category."""

    month: date
    scope: str
    kind: str
    code: str
    budget: str
    legacy: bool
    amount_minor: int


@dataclass(frozen=True)
class Column:
    """One expense category a report shows."""

    code: str
    label: dict[str, str]
    budget: str
    legacy: bool
    active: bool


def add_up(parts: Iterable[Slice]) -> dict[tuple[date, str], int]:
    """Add signed amounts by month and category kind.

    Returns:
        The totals that have a part.
    """
    found: dict[tuple[date, str], int] = {}
    for part in parts:
        key = (part.month, part.kind)
        found[key] = found.get(key, 0) + part.amount_minor
    return found


def by_category(parts: Iterable[Slice]) -> dict[date, dict[str, int]]:
    """Add spending by month and category. A stored debit is negative.

    Returns:
        Positive spending for each month that has a part.
    """
    found: dict[date, dict[str, int]] = {}
    for part in parts:
        bucket = found.setdefault(part.month, {})
        bucket[part.code] = bucket.get(part.code, 0) - part.amount_minor
    return found


def month_of(day: date) -> date:
    """Return the first day of the month that contains `day`.

    Returns:
        That date.
    """
    return date(day.year, day.month, 1)


def stamp(day: date) -> str:
    """Return a month as `YYYY-MM`.

    Returns:
        The text.
    """
    return f"{day.year:04d}-{day.month:02d}"
