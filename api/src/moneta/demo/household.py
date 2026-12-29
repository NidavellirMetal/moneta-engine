"""The people, scopes, and accounts of the synthetic household."""

from dataclasses import dataclass
from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from moneta.models import Account, HouseholdMember, Scope, ScopeShare, Tag


@dataclass(frozen=True)
class Household:
    """What the lines of the demonstration refer to."""

    house: Account
    own: Account
    card: Account
    cash: Account
    child: UUID


def settle_in(db: DbSession, since: date) -> Household:
    """Insert two adults, a child, their scopes with equal shares, and four accounts.

    Returns:
        The household.
    """
    ada, bia = _member("Ada", "adult"), _member("Bia", "adult")
    ada.pays_joint = True
    child = _member("Rui", "child")
    db.add_all([ada, bia, child, Tag(name="Férias", kind="trip")])
    db.flush()
    joint = db.scalars(select(Scope).where(Scope.code == "joint")).one()
    own = _scope("ada", ada)
    db.add_all([own, _scope("bia", bia)])
    for adult in (ada, bia):
        db.add(ScopeShare(scope_id=joint.id, member_id=adult.id, share_bp=5000, valid_from=since))
    db.flush()
    household = Household(
        house=_account("Conta da casa", "checking", joint.id),
        own=_account("Conta da Ada", "checking", own.id),
        card=_account("Cartão da casa", "credit_card", joint.id),
        cash=_account("Dinheiro", "cash", joint.id),
        child=child.id,
    )
    db.add_all([household.house, household.own, household.card, household.cash])
    db.flush()
    return household


def _member(name: str, kind: str) -> HouseholdMember:
    """Build a member. The adults settle with each other.

    Returns:
        The row.
    """
    return HouseholdMember(display_name=name, kind=kind, is_settlement_party=kind == "adult")


def _scope(code: str, member: HouseholdMember) -> Scope:
    """Build the personal scope of an adult.

    Returns:
        The row.
    """
    label: dict[str, object] = {"pt-PT": member.display_name, "en": member.display_name}
    return Scope(code=code, label=label, kind="personal", member_id=member.id)


def _account(name: str, kind: str, scope_id: UUID) -> Account:
    """Build an account in euros.

    Returns:
        The row.
    """
    institution = "Casa" if kind == "cash" else "Banco Teste"
    return Account(
        name=name, kind=kind, institution=institution, currency="EUR", default_scope_id=scope_id
    )
