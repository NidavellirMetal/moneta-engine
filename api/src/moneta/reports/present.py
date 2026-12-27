"""Turn monthly totals into the report document. Nothing is stored."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from fractions import Fraction

from moneta.reports.columns import Column, Slice, by_category, stamp
from moneta.reports.joint import kept
from moneta.reports.member import MemberMonth, member_months
from moneta.reports.partner import PartnerMonth, partner_months
from moneta.reports.settle import Party
from moneta.reports.shares import Dated, in_force

_BASIS = 10_000


@dataclass(frozen=True)
class Frame:
    """How a report is grouped and labelled."""

    legacy: bool
    group: str
    pending: tuple[int, int]
    columns: tuple[Column, ...]


@dataclass(frozen=True)
class Settlement:
    """The two adults, the joint shares of the partner, and what the partner owes."""

    payer: Party
    partner: Party
    shares: Dated
    transfer: int


@dataclass(frozen=True)
class JointView:
    """What the joint report needs beside the confirmed parts."""

    frame: Frame
    incomes: Dated
    settlement: Settlement | None


@dataclass(frozen=True)
class MemberView:
    """What one adult's report needs beside the confirmed parts."""

    frame: Frame
    scope: str
    shares: Dated


def joint_document(parts: Sequence[Slice], view: JointView) -> dict[str, object]:
    """Build the joint report.

    Returns:
        Periods, category totals, the settlement, and the pending figure.
    """
    frame = view.frame
    spent = by_category(part for part in parts if kept(part, legacy=frame.legacy))
    partner = _partner(parts, view)
    periods = [
        _joint_period(key, months, (spent, partner), view)
        for key, months in _grouped(spent.keys() | partner.keys(), frame.group)
    ]
    return {**_document(frame, periods), "settlement": _settlement(view.settlement)}


def member_document(parts: Sequence[Slice], view: MemberView) -> dict[str, object]:
    """Build one adult's report.

    Returns:
        Periods and the pending figure.
    """
    frame = view.frame
    rows = {
        row.month: row for row in member_months(parts, view.scope, view.shares, legacy=frame.legacy)
    }
    periods = [
        _member_period(key, [rows[month] for month in months], frame)
        for key, months in _grouped(rows, frame.group)
    ]
    return _document(frame, periods)


def period_key(month: date, group: str) -> str:
    """Name the group that contains a month.

    Returns:
        A month, a semester, or a year.
    """
    if group == "year":
        return f"{month.year:04d}"
    if group == "semester":
        half = 1 if month.month <= 6 else 2
        return f"{month.year:04d}-H{half}"
    return stamp(month)


def ratio_bp(part: int, whole: int) -> int | None:
    """Return a part of a whole in basis points.

    Returns:
        The rate, or None when there is nothing to compare with.
    """
    if whole <= 0:
        return None
    return int(Fraction(abs(part) * _BASIS, whole))


def _document(frame: Frame, periods: list[dict[str, object]]) -> dict[str, object]:
    """Wrap periods with the mode and the pending figure.

    Returns:
        The document.
    """
    return {
        "mode": "legacy" if frame.legacy else "corrected",
        "group": frame.group,
        "pending": {"count": frame.pending[0], "total_minor": frame.pending[1]},
        "periods": periods,
    }


def _grouped(months: Iterable[date], group: str) -> list[tuple[str, list[date]]]:
    """Put months into the requested groups.

    Returns:
        Each group and its months, oldest first.
    """
    found: dict[str, list[date]] = {}
    for month in sorted(months):
        found.setdefault(period_key(month, group), []).append(month)
    return list(found.items())


def _partner(parts: Sequence[Slice], view: JointView) -> dict[date, PartnerMonth]:
    """Index the partner's months.

    Returns:
        The months, or nothing when no pair settles.
    """
    if view.settlement is None:
        return {}
    scope = view.settlement.partner.scope
    rows = partner_months(parts, scope, view.settlement.shares, legacy=view.frame.legacy)
    return {row.month: row for row in rows}


def _joint_period(
    key: str,
    months: Sequence[date],
    found: tuple[dict[date, dict[str, int]], dict[date, PartnerMonth]],
    view: JointView,
) -> dict[str, object]:
    """Describe one joint period.

    Returns:
        The period. The rates compare a whole year with the reference income.
    """
    spent, partner = found
    amounts = _summed(spent.get(month, {}) for month in months)
    yearly = 0
    if view.frame.group == "year":
        yearly = in_force(view.incomes, date(months[0].year, 12, 31))
    return {
        "period": key,
        "categories": _categories(amounts, view.frame),
        "total_minor": sum(amounts.values()),
        "partner": _partner_figures([partner[month] for month in months if month in partner]),
        "fixed_rate_bp": ratio_bp(_of(amounts, _codes(view.frame, "fixed")), yearly),
        "discretionary_rate_bp": ratio_bp(
            _of(amounts, _codes(view.frame, "discretionary")), yearly
        ),
    }


def _partner_figures(rows: Sequence[PartnerMonth]) -> dict[str, int] | None:
    """Add the partner's months of one period.

    Returns:
        The figures, or None when no pair settles.
    """
    if not rows:
        return None
    return {
        "received_minor": sum(row.received for row in rows),
        "transferred_minor": sum(row.transferred for row in rows),
        "expenses_minor": sum(row.expenses for row in rows),
        "contribution_minor": sum(row.contribution for row in rows),
        "share_minor": sum(row.share for row in rows),
        "difference_minor": sum(row.difference for row in rows),
    }


def _member_period(key: str, rows: Sequence[MemberMonth], frame: Frame) -> dict[str, object]:
    """Describe one member period.

    Returns:
        The period.
    """
    return {
        "period": key,
        "received_minor": sum(row.received for row in rows),
        "invested_minor": sum(row.invested for row in rows),
        "categories": _categories(_summed(row.categories for row in rows), frame),
        "own_minor": sum(row.own for row in rows),
        "share_minor": sum(row.share for row in rows),
        "expenses_minor": sum(row.expenses for row in rows),
        "difference_minor": sum(row.difference for row in rows),
        **_member_rates(rows, frame),
    }


def _member_rates(rows: Sequence[MemberMonth], frame: Frame) -> dict[str, int | None]:
    """Compare a whole year with what the adult received.

    Returns:
        The three rates. Each is None in a shorter group.
    """
    base = sum(row.received for row in rows) if frame.group == "year" else 0
    fixed, free = _codes(frame, "fixed"), _codes(frame, "discretionary")
    return {
        "fixed_rate_bp": ratio_bp(sum(row.burden(fixed) for row in rows), base * _BASIS),
        "discretionary_rate_bp": ratio_bp(sum(row.burden(free) for row in rows), base * _BASIS),
        "investment_rate_bp": ratio_bp(sum(row.invested for row in rows), base),
    }


def _categories(amounts: Mapping[str, int], frame: Frame) -> list[dict[str, object]]:
    """List the columns of a period, in the order of the taxonomy.

    Returns:
        Every active category, and an archived one that has an amount.
    """
    return [
        {"code": item.code, "label": item.label, "amount_minor": amounts.get(item.code, 0)}
        for item in frame.columns
        if item.code in amounts or (item.active and (item.legacy or not frame.legacy))
    ]


def _summed(rows: Iterable[Mapping[str, int]]) -> dict[str, int]:
    """Add several months of categories.

    Returns:
        The totals by category code.
    """
    found: dict[str, int] = {}
    for row in rows:
        for code, amount in row.items():
            found[code] = found.get(code, 0) + amount
    return found


def _codes(frame: Frame, budget: str) -> frozenset[str]:
    """Name the categories of one budget class.

    Returns:
        Their codes.
    """
    return frozenset(item.code for item in frame.columns if item.budget == budget)


def _of(amounts: Mapping[str, int], codes: frozenset[str]) -> int:
    """Add the amounts of some categories.

    Returns:
        The total.
    """
    return sum(amount for code, amount in amounts.items() if code in codes)


def _settlement(found: Settlement | None) -> dict[str, object] | None:
    """Describe who transfers what.

    Returns:
        The two adults and the figure, or None when no pair settles.
    """
    if found is None:
        return None
    return {
        "payer": _person(found.payer),
        "partner": _person(found.partner),
        "transfer_minor": found.transfer,
    }


def _person(found: Party) -> dict[str, object]:
    """Name one adult.

    Returns:
        The id and the display name.
    """
    return {"member_id": str(found.member_id), "display_name": found.name}
