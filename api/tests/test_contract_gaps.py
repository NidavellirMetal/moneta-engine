"""Account details, present shares, user names, folded search, and answered suggestions."""

from datetime import UTC, date, datetime
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import delete

from auth_support import database
from import_support import _household
from json_support import document
from ledger_support import call, code_of, told
from moneta.models import RuleSuggestion
from moneta.schemas.accounts import AccountView
from moneta.schemas.rule_tools import DraftView, SuggestionPage
from moneta.schemas.rules import RulePage, RuleView
from moneta.schemas.scopes import ScopePage, SharesResult
from moneta.schemas.transactions import TxnPage
from moneta.schemas.users import UserPage
from report_support import Line, kept, post
from rule_lifecycle_support import _archive, _rule


def test_an_account_edit_keeps_what_it_does_not_name(account: tuple[TestClient, str]) -> None:
    """The first field used to need every other one, and a missing scope was cleared."""
    with _household(account) as (client, _name, account_id):
        path = f"/api/v1/accounts/{account_id}"
        first = _patched(client, path, {"closed_on": "2099-01-31"})
        assert first.closed_on == date(2099, 1, 31)
        assert first.default_scope_id is not None
        card = _patched(client, path, {"settlement_merchant_key": "CARTAO TESTE", "name": "Outra"})
        assert (card.name, card.settlement_merchant_key) == ("Outra", "CARTAO TESTE")
        assert (card.closed_on, card.default_scope_id) == (first.closed_on, first.default_scope_id)
        assert card.identifier_last4 is None
        opened = _patched(client, path, {"closed_on": None, "settlement_merchant_key": None})
        assert (opened.closed_on, opened.settlement_merchant_key) == (None, None)


def test_an_account_edit_refuses_an_empty_name_and_an_unknown_scope(
    account: tuple[TestClient, str],
) -> None:
    """Null clears only what can be empty, and a refused edit changes nothing."""
    with _household(account) as (client, _name, account_id):
        path = f"/api/v1/accounts/{account_id}"
        status, text = call(client, "PATCH", path, {"name": None})
        assert (status, code_of(text)) == (422, "invalid_body")
        body = {"name": "Nova", "default_scope_code": "ausente"}
        status, text = call(client, "PATCH", path, body)
        assert (status, code_of(text)) == (404, "not_found")
        assert _patched(client, path, {}).name != "Nova"


def test_the_shares_of_a_scope_are_read(account: tuple[TestClient, str]) -> None:
    """The newest date comes first. A share could only be written before."""
    with _household(account) as (client, _name, _account):
        scopes = told(client, "/api/v1/scopes?limit=200", ScopePage).items
        joint = next(scope.id for scope in scopes if scope.code == "joint")
        found = told(client, f"/api/v1/scopes/{joint}/shares", SharesResult).shares
        days = [share.valid_from for share in found]
        assert days == sorted(days, reverse=True)
        assert call(client, "GET", f"/api/v1/scopes/{uuid4()}/shares")[0] == 404


def test_the_users_are_listed_without_their_username(account: tuple[TestClient, str]) -> None:
    """A line names the person who confirmed it by id."""
    client, username = account
    assert client.get("/api/v1/users").status_code == 401
    with _household(account) as (client, _name, _account):
        status, text = call(client, "GET", "/api/v1/users?limit=200")
        assert status == 200, text
        assert username not in text
        me = document(client.get("/api/v1/auth/me").text)["id"]
        assert me in [user.id for user in UserPage.model_validate_json(text).items]
        first = told(client, "/api/v1/users?limit=1", UserPage)
        after = told(client, f"/api/v1/users?cursor={first.items[0].id}", UserPage)
        assert first.items[0].id not in [user.id for user in after.items]


def test_a_search_ignores_accents(account: tuple[TestClient, str]) -> None:
    """The stored description has none, so an accent used to find nothing."""
    with kept(account) as (client, _name, _checking, cash):
        word = f"PÃO{uuid4().hex[:6]}"
        post(client, Line(cash, "casa", -100, "2099-03-01", description=f"COMPRA {word}"))
        found = told(client, f"/api/v1/transactions?q={word.lower()}", TxnPage)
        assert found.count == 1


def test_a_suggestion_is_accepted_when_its_rule_is_saved(account: tuple[TestClient, str]) -> None:
    """Opening the draft used to close it, also when the person then left the page."""
    with _household(account) as (client, _name, _account):
        shop = f"LOJA {uuid4().hex[:8].upper()}"
        chosen = _suggested(shop)
        try:
            path = f"/api/v1/rule-suggestions/{chosen}:accept"
            assert not told(client, path, DraftView, {}).saved
            assert _open(client, chosen)
            body = _rule(f"regra {uuid4().hex[:8]}") | {"suggestion_id": str(chosen)}
            status, text = call(client, "POST", "/api/v1/rules", body)
            assert status == 201, text
            rule = RuleView.model_validate_json(text)
            assert not _open(client, chosen)
            listed = told(client, "/api/v1/rules?origin=suggestion&limit=200", RulePage)
            assert rule.id in [item.id for item in listed.items]
            again = _rule(f"regra {uuid4().hex[:8]}") | {"suggestion_id": str(chosen)}
            status, text = call(client, "POST", "/api/v1/rules", again)
            assert (status, code_of(text)) == (422, "rule_reference_invalid")
            _archive(client, rule.id)
        finally:
            with database() as db:
                db.execute(delete(RuleSuggestion).where(RuleSuggestion.id == chosen))


def _patched(client: TestClient, path: str, body: dict[str, object]) -> AccountView:
    """Edit an account.

    Returns:
        The account.
    """
    status, text = call(client, "PATCH", path, body)
    assert status == 200, text
    return AccountView.model_validate_json(text)


def _suggested(shop: str) -> UUID:
    """Store an open suggestion.

    Returns:
        Its id.
    """
    draft = _rule("modelo")
    with database() as db:
        row = RuleSuggestion(
            merchant_key=shop,
            sign="debit",
            proposed={
                "match": draft["match"],
                "action": draft["action"],
                "saved": False,
                "several_parts": False,
            },
            support=5,
            share_bp=10_000,
            status="open",
            created_at=datetime.now(UTC),
        )
        db.add(row)
        db.flush()
        return row.id


def _open(client: TestClient, suggestion_id: UUID) -> bool:
    """Look for an open suggestion.

    Returns:
        Whether the list holds it.
    """
    page = told(client, "/api/v1/rule-suggestions?limit=200", SuggestionPage)
    return str(suggestion_id) in [item.id for item in page.items]
