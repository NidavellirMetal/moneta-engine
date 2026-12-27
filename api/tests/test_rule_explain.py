"""A registered line can be explained. Explaining it does not change it."""

from uuid import uuid4

from fastapi.testclient import TestClient

from import_support import _household
from ledger_support import call, code_of, register, told
from moneta.schemas.explain import ExplainView
from moneta.schemas.rules import ClassifyView
from rule_lifecycle_support import _saved


def test_a_registered_line_has_a_trace(account: tuple[TestClient, str]) -> None:
    """Explain returns the step and does not add a line."""
    with _household(account) as (client, _name, account_id):
        txn_id = register(client, account_id)
        found = told(client, f"/api/v1/transactions/{txn_id}/explain", ExplainView)
        assert found.inactive_higher == []
        listed, page = call(client, "GET", "/api/v1/transactions")
        assert listed == 200, page
        assert page.count(txn_id) == 1


def test_a_live_rule_is_named(account: tuple[TestClient, str]) -> None:
    """Explain names the rule that would decide the line now. The step stays what it was."""
    with _household(account) as (client, _name, account_id):
        txn_id = register(client, account_id)
        rule_id, _text = _saved(client)
        found = told(client, f"/api/v1/transactions/{txn_id}/explain", ExplainView)
        assert found.step != "rule"
        assert found.rule is not None
        assert found.rule.id == rule_id
        assert found.current == ClassifyView(
            type="classify", scope_code="joint", category_code="casa", tags=[]
        )
        assert not found.stale_rule_version


def test_a_missing_line_is_not_found(account: tuple[TestClient, str]) -> None:
    """An unknown id is 404."""
    with _household(account) as (client, _name, _account):
        status, text = call(client, "GET", f"/api/v1/transactions/{uuid4()}/explain")
        assert status == 404, text
        assert code_of(text) == "not_found"
