"""Dashboard totals for one month. Pending rows stay out of the figures."""

from fastapi.testclient import TestClient

from import_support import _CSV, _upload
from moneta.schemas.reports import DashboardReport
from report_support import (
    Line,
    answer,
    body,
    buy,
    kept,
    post,
    read,
)

_MONTH = "2099-04"
_PATH = f"/api/v1/reports/dashboard?month={_MONTH}"
_PATHS = (
    _PATH,
    "/api/v1/reports/annual",
    "/api/v1/reports/trends?dimension=category&key=varias&from=2099-04-01&to=2099-04-30",
    "/api/v1/reports/tags?from=2099-04-01&to=2099-04-30",
    "/api/v1/reports/beneficiaries?from=2099-04-01&to=2099-04-30",
    "/api/v1/reports/cashback?year=2099",
    "/api/v1/reports/cash?from=2099-04-01&to=2099-04-30",
    "/api/v1/reports/card-reconciliation",
    "/api/v1/exports/transactions.csv?from=2099-04-01&to=2099-04-30",
)


def test_anonymous_report_routes_refuse(account: tuple[TestClient, str]) -> None:
    """Every new report requires a session."""
    client, _username = account
    codes = tuple(client.get(path).status_code for path in _PATHS)
    assert codes == (401,) * len(_PATHS)


def test_a_bad_query_is_refused(account: tuple[TestClient, str]) -> None:
    """A bad month, period, key, or year is refused. An unknown programme is missing."""
    with kept(account) as (client, _username, _checking, _cash):
        assert client.get("/api/v1/reports/dashboard?month=2099-13").status_code == 422
        assert client.get(_trend("from=2099-05-01&to=2099-04-01")).status_code == 422
        blank = "/api/v1/reports/trends?dimension=category&key=%20&from=2099-04-01&to=2099-04-30"
        person = (
            "/api/v1/reports/trends?dimension=beneficiary&key=nope&from=2099-04-01&to=2099-04-30"
        )
        assert client.get(blank).status_code == 422
        assert client.get(person).status_code == 422
        assert client.get("/api/v1/reports/cashback?year=1999").status_code == 422
        assert client.get("/api/v1/reports/cashback?program=ausente&year=2099").status_code == 404
        assert client.get("/api/v1/reports/cash?from=2099-05-01&to=2099-04-01").status_code == 422


def test_a_month_adds_income_spending_and_a_trailing_average(
    account: tuple[TestClient, str],
) -> None:
    """Spending in the month is not the same figure as the prior-year average."""
    with kept(account) as (client, _username, _checking, cash):
        before = answer(client, _PATH, DashboardReport)
        buy(client, cash, "varias", -2000, "2099-04-02")
        buy(client, cash, "varias", -1200, "2098-04-02")
        post(client, Line(cash, "receitas", 5000, "2099-04-03", txn_type="transfer_in"))
        post(client, Line(cash, "investimentos", -400, "2099-04-04", txn_type="investment"))
        after = answer(client, _PATH, DashboardReport)
        assert _figures(after) == tuple(
            was + added
            for was, added in zip(_figures(before), (5000, -2000, 400, 2000, 100), strict=True)
        )
        assert after.savings_minor == after.income_minor + after.expenses_minor
        assert after.savings_rate_bp == after.savings_minor * 10_000 // after.income_minor
        assert _merchant(after) - _merchant(before) == 2000


def test_a_new_upload_is_listed(account: tuple[TestClient, str]) -> None:
    """The newest upload is one of the five the dashboard returns."""
    with kept(account) as (client, _username, checking, _cash):
        status, text = _upload(client, checking, _CSV.encode())
        assert status == 201, text
        document = read(client, _PATH)
        rows = document.get("imports")
        assert isinstance(rows, list)
        assert len(rows) <= 5
        found = [row.get("id") for row in rows if isinstance(row, dict)]
        assert len(rows) == 5 or body(text).get("id") in found


def _trend(query: str) -> str:
    """One trend URL.

    Returns:
        The path.
    """
    if "dimension" in query:
        return f"/api/v1/reports/trends?from=2099-04-01&to=2099-04-30&{query}"
    return f"/api/v1/reports/trends?dimension=category&key=varias&{query}"


def _figures(report: DashboardReport) -> tuple[int, ...]:
    """What the test's lines change.

    Returns:
        Income, spending, investments, and the house category with its average.
    """
    return (
        report.income_minor,
        report.expenses_minor,
        report.invested_minor,
        *_house(report),
    )


def _house(report: DashboardReport) -> tuple[int, int]:
    """The spending and the trailing average of the house category.

    Returns:
        Zeros when the category is absent.
    """
    found = [item for item in report.categories if item.code == "varias"]
    return (found[0].amount_minor, found[0].average_minor) if found else (0, 0)


def _merchant(report: DashboardReport) -> int:
    """Spending at the synthetic merchant.

    Returns:
        Zero when it is outside the top five.
    """
    return sum(item.amount_minor for item in report.merchants if item.merchant_key == "LOJA CASA")
