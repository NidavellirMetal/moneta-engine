"""What was spent on each member of the household."""

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from moneta.models import Allocation, HouseholdMember, Txn


def beneficiary_totals(db: DbSession, start: date, end: date) -> list[dict[str, object]]:
    """Add up the parts that name a member. Spending is positive, as in a trend.

    Returns:
        One row for each member that a part of the period names, the largest first.
    """
    total = -func.sum(Allocation.amount_minor)
    stmt = (
        select(HouseholdMember.id, HouseholdMember.display_name, total)
        .join(Allocation, Allocation.beneficiary_id == HouseholdMember.id)
        .join(Txn, Txn.id == Allocation.txn_id)
        .where(Txn.value_date >= start, Txn.value_date <= end)
        .group_by(HouseholdMember.id, HouseholdMember.display_name)
        .order_by(total.desc(), HouseholdMember.id)
    )
    return [
        {"member_id": str(member), "display_name": name, "total_minor": int(amount)}
        for member, name, amount in db.execute(stmt)
    ]
