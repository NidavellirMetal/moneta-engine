"""Reference incomes, settlement adjustments, and saved views."""

from collections.abc import Iterator
from contextlib import contextmanager
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from auth_support import database
from import_support import _household
from json_support import document, documents
from ledger_support import call, code_of
from moneta.models import AuditLog, HouseholdMember, ReferenceIncome, Setting, SettlementAdjustment

_INCOMES = "/api/v1/settings/reference-income"
_ADJUSTMENTS = "/api/v1/settings/settlement-adjustments"
_VIEWS = "/api/v1/settings/saved-views"


@pytest.mark.parametrize("path", [_INCOMES, _ADJUSTMENTS, _VIEWS])
def test_a_session_is_required(account: tuple[TestClient, str], path: str) -> None:
    """Nobody reads these without signing in."""
    client, _name = account
    assert client.get(path).status_code == 401


def test_the_incomes_are_replaced_together(account: tuple[TestClient, str]) -> None:
    """The list comes back by date, and a second one takes its place."""
    with _household(account) as (client, _name, _account):
        try:
            sent = [_income("2024-01-01", 2000), _income("2020-01-01", 1500)]
            status, text = call(client, "PUT", _INCOMES, {"items": sent})
            assert status == 200, text
            days = [item["valid_from"] for item in documents(document(text)["items"])]
            assert days == ["2020-01-01", "2024-01-01"]
            status, text = call(client, "PUT", _INCOMES, {"items": sent[:1]})
            assert status == 200, text
            assert document(client.get(_INCOMES).text) == {"items": sent[:1]}
        finally:
            with database() as db:
                db.execute(delete(ReferenceIncome))


def test_an_income_that_makes_no_sense_is_refused(account: tuple[TestClient, str]) -> None:
    """A repeated day, no amount, and no month."""
    with _household(account) as (client, _name, _account):
        twice = [_income("2024-01-01", 2000), _income("2024-01-01", 1500)]
        none = [{**_income("2024-01-01", 2000), "months_per_year": 0}]
        for items in (twice, [_income("2024-01-01", 0)], none):
            status, text = call(client, "PUT", _INCOMES, {"items": items})
            assert (status, code_of(text)) == (422, "invalid_body")


def test_an_adjustment_is_added_listed_and_deleted(account: tuple[TestClient, str]) -> None:
    """The newest comes first, and the audit log keeps what was deleted."""
    with _household(account) as (client, _name, _account), _parties() as (first, second):
        days = ("2099-01-01", "2099-01-02", "2099-01-03")
        made = [_added(client, _adjustment(day, second, first)) for day in days]
        page = document(client.get(f"{_ADJUSTMENTS}?limit=2").text)
        assert [item["id"] for item in documents(page["items"])] == made[:0:-1]
        rest = document(client.get(f"{_ADJUSTMENTS}?cursor={page['next_cursor']}").text)
        assert documents(rest["items"])[0]["id"] == made[0]
        path = f"{_ADJUSTMENTS}/{made[0]}"
        assert [call(client, "DELETE", path)[0] for _time in range(2)] == [204, 404]
        assert _audited(made[0]) == ["create", "delete"]


def test_a_foreign_cursor_of_adjustments_is_refused(account: tuple[TestClient, str]) -> None:
    """Only a cursor of this list is read."""
    with _household(account) as (client, _name, _account):
        bad = client.get(f"{_ADJUSTMENTS}?cursor=nope")
        assert code_of(bad.text) == "invalid_cursor"


@contextmanager
def _parties() -> Iterator[tuple[str, str]]:
    """Add two adults who settle, and remove them with their adjustments.

    Yields:
        Their ids.
    """
    pair = _adult(party=True), _adult(party=True)
    try:
        yield pair
    finally:
        with database() as db:
            payer = SettlementAdjustment.payer_member_id.in_(pair)
            db.execute(delete(SettlementAdjustment).where(payer))
            db.execute(delete(HouseholdMember).where(HouseholdMember.id.in_(pair)))


def _added(client: TestClient, body: dict[str, object]) -> str:
    """Save an adjustment.

    Returns:
        Its id.
    """
    status, text = call(client, "POST", _ADJUSTMENTS, body)
    assert status == 201, text
    return str(document(text)["id"])


def test_an_adjustment_needs_two_adults_who_settle(account: tuple[TestClient, str]) -> None:
    """The same adult twice, one who does not settle, and one who does not exist."""
    with _household(account) as (client, _name, _account):
        party, other = _adult(party=True), _adult(party=False)
        try:
            for payee in (party, other, str(uuid4())):
                body = _adjustment("2099-01-01", party, payee)
                status, text = call(client, "POST", _ADJUSTMENTS, body)
                assert (status, code_of(text)) == (422, "invalid_body")
        finally:
            with database() as db:
                members = HouseholdMember.id.in_((party, other))
                db.execute(delete(HouseholdMember).where(members))


def test_saved_views_belong_to_the_user(account: tuple[TestClient, str]) -> None:
    """They come back in their order, and a repeated name is refused."""
    with _household(account) as (client, _name, _account):
        try:
            assert document(client.get(_VIEWS).text) == {"items": []}
            views = [_view("Casa"), _view("Carro")]
            status, text = call(client, "PUT", _VIEWS, {"items": views})
            assert status == 200, text
            assert document(client.get(_VIEWS).text) == {"items": views}
            status, text = call(client, "PUT", _VIEWS, {"items": [_view("Casa"), _view("casa")]})
            assert (status, code_of(text)) == (422, "invalid_body")
            with database() as db:
                named = select(func.count()).select_from(Setting)
                assert db.scalar(named.where(Setting.key.like("saved_views.%"))) == 1
        finally:
            with database() as db:
                db.execute(delete(Setting).where(Setting.key.like("saved_views.%")))


def _income(day: str, monthly: int) -> dict[str, object]:
    """Build a reference income.

    Returns:
        The document.
    """
    return {
        "label": "Rendimento de teste",
        "monthly_minor": monthly,
        "months_per_year": 14,
        "valid_from": day,
    }


def _adjustment(day: str, payer: str, payee: str) -> dict[str, object]:
    """Build an adjustment.

    Returns:
        The document.
    """
    return {
        "entry_date": day,
        "label": "Acerto de teste",
        "amount_minor": 5000,
        "payer_member_id": payer,
        "payee_member_id": payee,
    }


def _view(name: str) -> dict[str, object]:
    """Build a saved view.

    Returns:
        The document.
    """
    return {"name": name, "page": "transactions", "query": "category=casa&min=10"}


def _adult(*, party: bool) -> str:
    """Store an adult.

    Returns:
        The id.
    """
    with database() as db:
        row = HouseholdMember(display_name="Membro", kind="adult", is_settlement_party=party)
        db.add(row)
        db.flush()
        return str(row.id)


def _audited(adjustment_id: str) -> list[str]:
    """Read what was done to an adjustment.

    Returns:
        The actions, oldest first.
    """
    with database() as db:
        stmt = select(AuditLog.action).where(AuditLog.entity_id == adjustment_id)
        return list(db.scalars(stmt.order_by(AuditLog.id)))
