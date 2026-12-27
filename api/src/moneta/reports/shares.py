"""Figures that hold from a date: a joint share, and the reference income."""

from collections.abc import Sequence
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from moneta.models import ReferenceIncome, Scope, ScopeShare

Dated = Sequence[tuple[date, int]]


def in_force(rows: Dated, day: date) -> int:
    """Return the figure in force on `day`.

    Args:
        rows: Each start date and its figure, oldest first.
        day: The day to read.

    Returns:
        The figure, or zero when none starts on or before `day`.
    """
    found = 0
    for start, figure in rows:
        if start <= day:
            found = figure
    return found


def shares_of(db: DbSession, member_id: object) -> Dated:
    """List one adult's joint shares.

    Returns:
        Each start date and its basis points, oldest first.
    """
    stmt = (
        select(ScopeShare.valid_from, ScopeShare.share_bp)
        .join(Scope, Scope.id == ScopeShare.scope_id)
        .where(Scope.kind == "joint", ScopeShare.member_id == member_id)
        .order_by(ScopeShare.valid_from)
    )
    return tuple((day, basis) for day, basis in db.execute(stmt))


def yearly_incomes(db: DbSession) -> Dated:
    """List the reference income of a whole year.

    Returns:
        Each start date and the income of twelve months with its extra pay, oldest first.
    """
    stmt = select(
        ReferenceIncome.valid_from, ReferenceIncome.monthly_minor, ReferenceIncome.months_per_year
    ).order_by(ReferenceIncome.valid_from, ReferenceIncome.id)
    return tuple((day, monthly * months) for day, monthly, months in db.execute(stmt))
