"""The joint transfer figure. It reads confirmed lines and settlement adjustments."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from moneta.models import HouseholdMember, Scope, SettlementAdjustment
from moneta.reports.ledger import slices_between
from moneta.reports.partner import partner_months
from moneta.reports.shares import shares_of

_OPENING = date(2000, 1, 1)


def pair_of(ids: Sequence[UUID]) -> tuple[UUID, UUID] | None:
    """Keep a pair of settlement parties.

    Returns:
        The two ids, oldest first, or None when the count is not two.
    """
    unique = tuple(dict.fromkeys(ids))
    if len(unique) != 2:
        return None
    return unique[0], unique[1]


def transfer_minor(difference: int, paid_by_second: int, paid_by_first: int) -> int:
    """Return what the second adult should transfer.

    Returns:
        A positive amount when the second adult owes the first.
    """
    return paid_by_second - paid_by_first - difference


@dataclass(frozen=True)
class Party:
    """One of the two adults who settle the joint spending."""

    member_id: UUID
    name: str
    scope: str


def settling_pair(db: DbSession) -> tuple[Party, Party] | None:
    """Find who pays the joint spending, and who transfers a share.

    Returns:
        The payer and the partner, or None when the household does not have two adults.
    """
    pair = pair_of(_parties(db))
    if pair is None:
        return None
    return _party(db, pair[0]), _party(db, pair[1])


def joint_transfer(db: DbSession, end: date) -> int | None:
    """Sum the transfer figure through `end`.

    Returns:
        The minor units, or None when the household does not have two adults.
    """
    pair = settling_pair(db)
    return None if pair is None else pair_transfer(db, pair, end)


def pair_transfer(db: DbSession, pair: tuple[Party, Party], end: date) -> int:
    """Sum what the partner should transfer through `end`.

    Returns:
        The minor units. A positive amount is owed to the payer.
    """
    payer, partner = pair
    parts = slices_between(db, _OPENING, end)
    shares = shares_of(db, partner.member_id)
    months = partner_months(parts, partner.scope, shares, legacy=False)
    difference = sum(month.difference for month in months)
    paid_by_second, paid_by_first = _adjustments(db, end, (payer.member_id, partner.member_id))
    return transfer_minor(difference, paid_by_second, paid_by_first)


def _party(db: DbSession, member_id: UUID) -> Party:
    """Name one adult that has a personal scope.

    Returns:
        The adult.
    """
    stmt = (
        select(HouseholdMember.display_name, Scope.code)
        .join(Scope, Scope.member_id == HouseholdMember.id)
        .where(HouseholdMember.id == member_id, Scope.kind == "personal")
        .order_by(Scope.code)
        .limit(1)
    )
    name, scope = db.execute(stmt).one()
    return Party(member_id, name, scope)


def _parties(db: DbSession) -> tuple[UUID, ...]:
    """List settlement adults that have a personal scope.

    Returns:
        Their ids, oldest first.
    """
    stmt = (
        select(HouseholdMember.id)
        .join(Scope, Scope.member_id == HouseholdMember.id)
        .where(Scope.kind == "personal", HouseholdMember.is_settlement_party.is_(True))
        .order_by(HouseholdMember.id)
    )
    return tuple(db.scalars(stmt).all())


def _adjustments(db: DbSession, end: date, pair: tuple[UUID, UUID]) -> tuple[int, int]:
    """Sum adjustments in each direction through `end`.

    Returns:
        Amounts the second adult paid the first, then the reverse.
    """
    first, second = pair
    paid_by_second = 0
    paid_by_first = 0
    stmt = select(
        SettlementAdjustment.payer_member_id,
        SettlementAdjustment.payee_member_id,
        SettlementAdjustment.amount_minor,
    ).where(SettlementAdjustment.entry_date <= end)
    for payer, payee, amount in db.execute(stmt):
        paid_by_second, paid_by_first = _add(
            (payer, payee, amount),
            (first, second),
            (paid_by_second, paid_by_first),
        )
    return paid_by_second, paid_by_first


def _add(
    row: tuple[object, object, object],
    pair: tuple[UUID, UUID],
    totals: tuple[int, int],
) -> tuple[int, int]:
    """Add one adjustment when it is between the two adults.

    Returns:
        The updated totals.
    """
    payer, payee, amount = row
    first, second = pair
    paid_by_second, paid_by_first = totals
    if not isinstance(amount, int) or isinstance(amount, bool):
        return totals
    if payer == second and payee == first:
        return paid_by_second + amount, paid_by_first
    if payer == first and payee == second:
        return paid_by_second, paid_by_first + amount
    return totals
