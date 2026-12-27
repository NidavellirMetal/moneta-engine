"""Two equal corrections of a merchant suggest a rule. Synthetic rows only."""

from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy import select

from feedback_support import rule_for
from import_support import _household
from ledger_support import call
from moneta.models import RuleSuggestion
from pipeline_support import Line, confirm, merchant, session, staged
from refresh_support import refreshed


def test_two_equal_corrections_suggest_a_rule(account: tuple[TestClient, str]) -> None:
    """The confirmation queues the job, and the batch need not be done."""
    shop = merchant()
    with _household(account) as (client, _name, account_id):
        first, second, _waiting = _bought(client, account_id, shop, -700, -800, -900)
        for row in (first, second):
            assert confirm(client, row, category="saude")[0] == 200
        refreshed("suggest_rules")
        ((status, support, category),) = _suggested(shop)
        assert (status, support, category) == ("open", 2, "saude")


def test_one_correction_or_two_different_ones_suggest_nothing(
    account: tuple[TestClient, str],
) -> None:
    """A confirmation without a change is no correction."""
    shop = merchant()
    with _household(account) as (client, _name, account_id):
        rows = _bought(client, account_id, shop, -700, -800, -900, 500)
        chosen = ("saude", None, "casa", "saude")
        for row, category in zip(rows, chosen, strict=True):
            assert confirm(client, row, category=category)[0] == 200
        refreshed("suggest_rules")
        assert _suggested(shop) == []


def test_a_rule_that_already_gives_the_label_needs_no_suggestion(
    account: tuple[TestClient, str],
) -> None:
    """The rule was saved between the corrections and the job."""
    shop = merchant()
    with _household(account) as (client, _name, account_id):
        rows = _bought(client, account_id, shop, -700, -800)
        rule_for(client, shop, "saude")
        for row in rows:
            assert confirm(client, row, category="saude")[0] == 200
        refreshed("suggest_rules")
        assert _suggested(shop) == []


def test_a_dismissed_or_snoozed_pair_stays_as_it_is(account: tuple[TestClient, str]) -> None:
    """More corrections do not bring it back."""
    shops = (merchant(), merchant())
    with _household(account) as (client, _name, account_id):
        for shop, body in zip(shops, ({}, {"snooze_days": 90}), strict=True):
            first, second, third = _bought(client, account_id, shop, -700, -800, -900)
            for row in (first, second):
                assert confirm(client, row, category="saude")[0] == 200
            refreshed("suggest_rules")
            _dismiss(client, shop, dict(body))
            assert confirm(client, third, category="saude")[0] == 200
            refreshed("suggest_rules")
        assert [status for status, _n, _c in _suggested(shops[0])] == ["dismissed"]
        assert [(status, n) for status, n, _c in _suggested(shops[1])] == [("open", 2)]


def _bought(client: TestClient, account_id: str, shop: str, *cents: int) -> list[dict[str, object]]:
    """Upload lines of one shop. A positive amount is money back.

    Returns:
        The rows.
    """
    lines = [
        Line(date(2024, 5, day + 1), f"COMPRA {shop}", amount) for day, amount in enumerate(cents)
    ]
    return staged(client, account_id, lines)


def _dismiss(client: TestClient, shop: str, body: dict[str, object]) -> None:
    """Close or snooze the suggestion of a shop through its route."""
    with session() as db:
        stmt = select(RuleSuggestion.id).where(RuleSuggestion.merchant_key.contains(shop))
        found = db.scalars(stmt).one()
    status, text = call(client, "POST", f"/api/v1/rule-suggestions/{found}:dismiss", body)
    assert status == 200, text
    if body:
        # The API under test has its own clock; the worker here has today's.
        with session() as db:
            db.get_one(RuleSuggestion, found).snooze_until = date(2099, 1, 1)
            db.commit()


def _suggested(shop: str) -> list[tuple[str, int, object]]:
    """Read the suggestions for a shop.

    Returns:
        The status, the support, and the category of each.
    """
    with session() as db:
        stmt = select(RuleSuggestion).where(RuleSuggestion.merchant_key.contains(shop))
        return [(row.status, row.support, _category(row.proposed)) for row in db.scalars(stmt)]


def _category(proposed: dict[str, object]) -> object:
    """Return the category that a draft would set."""
    action = proposed["action"]
    assert isinstance(action, dict)
    return action["category_code"]
