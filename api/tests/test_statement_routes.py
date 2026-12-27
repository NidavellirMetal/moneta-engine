"""The statement pages read totals, lines, and the debit. Synthetic rows only."""

from datetime import date

from fastapi.testclient import TestClient

from json_support import document, documents, nested
from ledger_support import call
from pipeline_support import confirm, rows_of
from refresh_support import refreshed
from relink_support import migrated_debit
from statement_support import card_file, card_household, earlier_statement, uploaded

_JAN = ("06/01/2024", "COMPRA NO PERIODO", "-", "10,00", "110,00")
_MORE = ("07/01/2024", "COMPRA LOJA TESTE", "-", "5,00", "115,00")
_JOB = "recompute_links"


def test_a_statement_lists_its_totals_and_what_is_missing(
    account: tuple[TestClient, str],
) -> None:
    """Before any line is confirmed, the whole statement is missing."""
    with card_household(account) as (client, _checking, card):
        batch = uploaded(client, card, card_file(_JAN, _MORE))
        (found,) = _listed(client, f"account_id={card}")
        assert found["batch_id"] == batch
        assert (found["account_id"], found["amount_debited_minor"]) == (card, 3000)
        assert (found["line_count"], found["pending_count"]) == (0, 2)
        assert (found["status"], found["debit_difference_minor"]) == ("missing_debit", None)
        assert (found["purchases_minor"], found["lines_difference_minor"]) == (-1500, 1500)


def test_a_statement_shows_its_lines_and_its_debit(account: tuple[TestClient, str]) -> None:
    """A confirmed statement with an exact debit is reconciled."""
    with card_household(account) as (client, checking, card):
        batch = uploaded(client, card, card_file(_JAN, _MORE))
        for row in rows_of(client, batch):
            assert confirm(client, row)[0] == 200
        debit = migrated_debit(checking, date(2024, 2, 19), 3000)
        refreshed(_JOB)
        (older,) = _listed(client, f"account_id={card}&year=2024")
        detail = _read(client, f"/api/v1/statements/{older['id']}")
        assert (detail["status"], detail["lines_difference_minor"]) == ("reconciled", 0)
        assert (detail["line_count"], detail["lines_minor"]) == (2, -1500)
        assert [line["amount_minor"] for line in documents(detail["lines"])] == [-1000, -500]
        assert nested(detail["debit"])["txn_id"] == debit
        assert detail["debit_difference_minor"] == 0


def test_statements_page_newest_first(account: tuple[TestClient, str]) -> None:
    """The cursor belongs to the filters that wrote it."""
    with card_household(account) as (client, _checking, card):
        uploaded(client, card, card_file(_JAN))
        earlier_statement(card)
        first = _read(client, f"/api/v1/statements?account_id={card}&limit=1")
        (newest,) = documents(first["items"])
        cursor = first["next_cursor"]
        second = _read(client, f"/api/v1/statements?account_id={card}&limit=1&cursor={cursor}")
        (older,) = documents(second["items"])
        assert str(newest["period_end"]) > str(older["period_end"])
        assert second["next_cursor"] is None
        status, text = call(client, "GET", f"/api/v1/statements?limit=1&cursor={cursor}")
        assert status == 422 and document(text)["code"] == "invalid_cursor"


def test_an_unknown_statement_and_year_are_refused(account: tuple[TestClient, str]) -> None:
    """Refusals are problems."""
    with card_household(account) as (client, _checking, _card):
        missing = "/api/v1/statements/00000000-0000-0000-0000-000000000000"
        assert call(client, "GET", missing)[0] == 404
        assert call(client, "GET", "/api/v1/statements?year=0")[0] == 422


def test_the_statement_routes_require_a_session(account: tuple[TestClient, str]) -> None:
    """Statements are not public."""
    client, _username = account
    paths = ("/api/v1/statements", "/api/v1/statements/00000000-0000-0000-0000-000000000000")
    assert [client.get(path).status_code for path in paths] == [401, 401]


def _read(client: TestClient, path: str) -> dict[str, object]:
    """Read a document.

    Returns:
        It.
    """
    status, text = call(client, "GET", path)
    assert status == 200, text
    return document(text)


def _listed(client: TestClient, query: str) -> list[dict[str, object]]:
    """Read one page of statements.

    Returns:
        The items.
    """
    return documents(_read(client, f"/api/v1/statements?{query}")["items"])
