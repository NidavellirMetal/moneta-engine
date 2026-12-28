"""What was spent on each member. Every period here is one that no other test uses."""

from fastapi.testclient import TestClient

from auth_support import csrf
from moneta.schemas.reports import BeneficiaryReport
from report_support import answer, body, kept, part

_PATH = "/api/v1/reports/beneficiaries?from=2097-03-01&to=2097-03-31"


def test_the_report_adds_up_each_member(account: tuple[TestClient, str]) -> None:
    """The largest comes first, a refund lowers a total, and a split counts part by part."""
    with kept(account) as (client, _username, _checking, cash):
        first, second = _member(client, "Teste Um"), _member(client, "Teste Dois")
        _spend(client, cash, "2097-03-01", (-300, first), (-900, second), (-50, None))
        _spend(client, cash, "2097-03-31", (-500, first))
        _spend(client, cash, "2097-03-15", (100, first))
        _spend(client, cash, "2097-04-01", (-7000, first))
        _spend(client, cash, "2097-02-28", (-7000, first))
        report = answer(client, _PATH, BeneficiaryReport)
        found = [(row.member_id, row.display_name, row.total_minor) for row in report.beneficiaries]
        assert found == [(second, "Teste Dois", 900), (first, "Teste Um", 700)]


def test_a_member_without_a_line_is_not_listed(account: tuple[TestClient, str]) -> None:
    """The report names who a line was for, not the whole household."""
    with kept(account) as (client, _username, _checking, cash):
        absent = _member(client, "Teste Ausente")
        _spend(client, cash, "2097-03-02", (-100, None))
        report = answer(client, _PATH, BeneficiaryReport)
        assert absent not in [row.member_id for row in report.beneficiaries]


def test_a_reversed_period_is_refused(account: tuple[TestClient, str]) -> None:
    """As in every other report."""
    with kept(account) as (client, _username, _checking, _cash):
        sent = client.get("/api/v1/reports/beneficiaries?from=2097-04-01&to=2097-03-01")
        assert sent.status_code == 422


def _member(client: TestClient, name: str) -> str:
    """Create a child.

    Returns:
        The member id.
    """
    sent = client.post(
        "/api/v1/members", json={"display_name": name, "kind": "child"}, headers=csrf(client)
    )
    assert sent.status_code == 201, sent.text
    return str(body(sent.text)["id"])


def _spend(client: TestClient, cash: str, day: str, *parts: tuple[int, str | None]) -> None:
    """Register one line whose parts name a member, or nobody."""
    total = sum(amount for amount, _member_id in parts)
    payload = {
        "account_id": cash,
        "booking_date": day,
        "value_date": day,
        "description": "COMPRA LOJA CASA",
        "amount_minor": total,
        "currency": "EUR",
        "txn_type": "purchase" if total < 0 else "refund",
        "allocations": [
            part(amount, "joint", "varias") | {"beneficiary_id": member} for amount, member in parts
        ],
    }
    sent = client.post("/api/v1/transactions", json=payload, headers=csrf(client))
    assert sent.status_code == 201, sent.text
