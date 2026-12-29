"""The joint report names who settles, and agrees with the dashboard."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import delete, select, update

from auth_support import database
from json_support import document, documents, nested
from ledger_support import call
from moneta.models import HouseholdMember, ReferenceIncome, Scope, ScopeShare
from report_support import Line, buy, kept, post, read

_JOINT = "/api/v1/reports/joint?from=2099-05-01&to=2099-05-31&group=year"


def test_the_joint_report_agrees_with_the_dashboard(account: tuple[TestClient, str]) -> None:
    """The second adult owes half of the joint spending, less what the adult brought in."""
    with kept(account) as (client, _username, _checking, cash), _pair() as scope:
        buy(client, cash, "casa", -1000, "2099-05-02")
        post(client, Line(cash, "receitas", 200, "2099-05-03", scope, "transfer_in"))
        report = read(client, _JOINT)
        settlement = nested(report["settlement"])
        assert nested(settlement["partner"])["display_name"] == "Membro Dois"
        (period,) = documents(report["periods"])
        figures = nested(period["partner"])
        assert (figures["received_minor"], figures["share_minor"]) == (200, 500)
        assert figures["difference_minor"] == -300
        assert period["fixed_rate_bp"] == 1000
        board = read(client, "/api/v1/reports/dashboard?month=2099-05")
        assert settlement["transfer_minor"] == board["transfer_minor"]


@contextmanager
def _pair() -> Iterator[str]:
    """Make two adults the only ones who settle, with a reference income of 10000 a year.

    Yields:
        The personal scope code of the second adult.
    """
    # The payer has the later id, so the order of the ids cannot give the right answer.
    second, first = sorted((uuid4(), uuid4()))
    codes = (f"p{uuid4().hex[:8]}", f"p{uuid4().hex[:8]}")
    income = uuid4()
    with database() as db:
        party = HouseholdMember.is_settlement_party.is_(True)
        others = list(db.scalars(select(HouseholdMember.id).where(party)))
        _settle(others, party=False)
        db.add(_adult(first, "Membro Um", pays=True))
        db.add(_adult(second, "Membro Dois", pays=False))
        db.flush()
        joint = db.scalars(select(Scope.id).where(Scope.code == "joint")).one()
        for member, code in zip((first, second), codes, strict=True):
            db.add(Scope(code=code, label={"pt-PT": code}, kind="personal", member_id=member))
            db.add(
                ScopeShare(
                    scope_id=joint, member_id=member, share_bp=5000, valid_from=date(2000, 1, 1)
                )
            )
        db.add(_income(income))
    try:
        yield codes[1]
    finally:
        _forget((first, second), income)
        _settle(others, party=True)


def _adult(member_id: UUID, name: str, *, pays: bool) -> HouseholdMember:
    """Build one adult who settles.

    Returns:
        The row.
    """
    return HouseholdMember(
        id=member_id,
        display_name=name,
        kind="adult",
        is_settlement_party=True,
        pays_joint=pays,
    )


def _income(income_id: UUID) -> ReferenceIncome:
    """Build a reference income that starts after any other.

    Returns:
        The row.
    """
    return ReferenceIncome(
        id=income_id,
        label="Rendimento de teste",
        monthly_minor=1000,
        months_per_year=10,
        valid_from=date(2099, 1, 1),
    )


def _settle(members: list[UUID], *, party: bool) -> None:
    """Change who takes part in the settlement."""
    with database() as db:
        chosen = HouseholdMember.id.in_(members)
        db.execute(update(HouseholdMember).where(chosen).values(is_settlement_party=party))


def _unmark(members: tuple[UUID, UUID]) -> None:
    """Let nobody pay the joint bills."""
    with database() as db:
        chosen = HouseholdMember.id.in_(members)
        db.execute(update(HouseholdMember).where(chosen).values(pays_joint=False))


def _forget(members: tuple[UUID, UUID], income: UUID) -> None:
    """Take the two adults out of the settlement. The ledger still names their scopes."""
    with database() as db:
        db.execute(delete(ScopeShare).where(ScopeShare.member_id.in_(members)))
        db.execute(delete(ReferenceIncome).where(ReferenceIncome.id == income))
    _unmark(members)
    _settle(list(members), party=False)


def test_the_mark_of_the_payer_decides_who_transfers(account: tuple[TestClient, str]) -> None:
    """Without the mark there is no figure. Moving it turns the two adults around."""
    with kept(account) as (client, _username, _checking, _cash), _pair():
        before = nested(read(client, _JOINT)["settlement"])
        payer, partner = nested(before["payer"]), nested(before["partner"])
        assert payer["display_name"] == "Membro Um"
        path = f"/api/v1/members/{partner['member_id']}"
        status, text = call(client, "PATCH", path, {"pays_joint": True})
        assert (status, document(text)["pays_joint"]) == (200, True)
        after = nested(read(client, _JOINT)["settlement"])
        assert (after["payer"], after["partner"]) == (partner, payer)
        assert call(client, "PATCH", path, {"pays_joint": False})[0] == 200
        report = read(client, _JOINT)
        assert report["settlement"] is None
        board = read(client, "/api/v1/reports/dashboard?month=2099-05")
        assert board["transfer_minor"] is None


def test_an_adjustment_raises_what_its_payer_owes(account: tuple[TestClient, str]) -> None:
    """It is a debt. A payment is a transfer line in the ledger."""
    with kept(account) as (client, _username, _checking, _cash), _pair():
        before = nested(read(client, _JOINT)["settlement"])
        payer, partner = nested(before["payer"]), nested(before["partner"])
        body: dict[str, object] = {
            "entry_date": "2099-05-10",
            "label": "Acerto de teste",
            "amount_minor": 700,
            "payer_member_id": partner["member_id"],
            "payee_member_id": payer["member_id"],
        }
        status, text = call(client, "POST", "/api/v1/settings/settlement-adjustments", body)
        assert status == 201, text
        after = nested(read(client, _JOINT)["settlement"])
        path = f"/api/v1/settings/settlement-adjustments/{document(text)['id']}"
        assert call(client, "DELETE", path)[0] == 204
        assert (before["transfer_minor"], after["transfer_minor"]) == (0, 700)
