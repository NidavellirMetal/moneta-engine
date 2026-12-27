"""Rules and split templates follow a subcategory or a tag that changes its name."""

from collections.abc import Mapping
from uuid import uuid4

from fastapi.testclient import TestClient

from import_support import _household
from json_support import document, documents, nested
from ledger_support import call, told
from moneta.schemas.rules import RevisionList
from rule_lifecycle_support import _archive, _category, _rule, _sub


def test_a_new_subcategory_code_reaches_rules_and_templates(
    account: tuple[TestClient, str],
) -> None:
    """A rename used to leave both with a code that no longer exists."""
    with _household(account) as (client, _name, _account):
        category, category_id = _category(client)
        old, new = _code(), _code()
        _old, sub_id = _sub(client, category_id, old)
        labels = {"category_code": category, "subcategory_code": old}
        rule_id, template_id = _users(client, labels)
        body = {"code": new, "label": {"pt-PT": "Detalhe"}}
        _ok(client, "PATCH", f"/api/v1/subcategories/{sub_id}", body)
        assert _action(client, rule_id)["subcategory_code"] == new
        assert _part(client, template_id)["subcategory_code"] == new
        _clean(client, rule_id, template_id)


def test_a_merge_reaches_split_templates(account: tuple[TestClient, str]) -> None:
    """The template names the subcategory that stays."""
    with _household(account) as (client, _name, _account):
        category, category_id = _category(client)
        old, new = _code(), _code()
        _old, source = _sub(client, category_id, old)
        _new, target = _sub(client, category_id, new)
        labels = {"category_code": category, "subcategory_code": old}
        rule_id, template_id = _users(client, labels)
        _ok(client, "POST", f"/api/v1/subcategories/{source}:merge", {"into_id": target})
        assert _part(client, template_id)["subcategory_code"] == new
        listed = _ok(client, "GET", f"/api/v1/categories/{category_id}/subcategories")
        assert [item["code"] for item in documents(listed["items"])] == [new]
        _clean(client, rule_id, template_id)


def test_a_new_tag_name_reaches_rules_and_templates(account: tuple[TestClient, str]) -> None:
    """A tag is free text, and its case does not matter."""
    with _household(account) as (client, _name, _account):
        category, _category_id = _category(client)
        old, new = f"Férias {_code()}", f"Viagem {_code()}"
        tag = _ok(client, "POST", "/api/v1/tags", {"name": old, "kind": "trip"})
        labels: dict[str, object] = {"category_code": category, "tags": [old.upper()]}
        rule_id, template_id = _users(client, labels)
        _ok(client, "PATCH", f"/api/v1/tags/{tag['id']}", {"name": new, "kind": "trip"})
        assert _action(client, rule_id)["tags"] == [new]
        assert _part(client, template_id)["tags"] == [new]
        history = told(client, f"/api/v1/rules/{rule_id}/revisions", RevisionList)
        assert history.items[-1].change_note == "rename"
        assert history.items[-1].changed_fields == ["action"]
        _clean(client, rule_id, template_id)


def test_a_new_kind_keeps_the_rules_as_they_are(account: tuple[TestClient, str]) -> None:
    """Nothing names the kind of a tag."""
    with _household(account) as (client, _name, _account):
        category, _category_id = _category(client)
        name = f"Obra {_code()}"
        tag = _ok(client, "POST", "/api/v1/tags", {"name": name, "kind": "project"})
        rule_id, template_id = _users(client, {"category_code": category, "tags": [name]})
        _ok(client, "PATCH", f"/api/v1/tags/{tag['id']}", {"name": name, "kind": "event"})
        history = _ok(client, "GET", f"/api/v1/rules/{rule_id}/revisions")
        assert len(documents(history["items"])) == 1
        _clean(client, rule_id, template_id)


def _users(client: TestClient, labels: Mapping[str, object]) -> tuple[str, str]:
    """Save a rule and a template with these labels.

    Returns:
        The rule id and the template id.
    """
    rule = _rule(f"regra {_code()}")
    rule["action"] = {"type": "classify", **labels}
    part = {"part": "remainder", "scope_code": "joint", **labels}
    fixed = {"part": "fixed", "minor": 100, "scope_code": "joint", "category_code": "casa"}
    template = {"name": f"modelo {_code()}", "parts": [part, fixed]}
    saved = _ok(client, "POST", "/api/v1/rules", rule)
    kept = _ok(client, "POST", "/api/v1/split-templates", template)
    return str(saved["id"]), str(kept["id"])


def _clean(client: TestClient, rule_id: str, template_id: str) -> None:
    """Remove the rule and the template."""
    _archive(client, rule_id)
    status, text = call(client, "DELETE", f"/api/v1/split-templates/{template_id}")
    assert status == 204, text


def _action(client: TestClient, rule_id: str) -> dict[str, object]:
    """Read the action of a rule.

    Returns:
        The document.
    """
    return nested(_ok(client, "GET", f"/api/v1/rules/{rule_id}")["action"])


def _part(client: TestClient, template_id: str) -> dict[str, object]:
    """Read the first part of a template.

    Returns:
        The document.
    """
    page = _ok(client, "GET", "/api/v1/split-templates?limit=200")
    (found,) = [item for item in documents(page["items"]) if item["id"] == template_id]
    return documents(found["parts"])[0]


def _ok(
    client: TestClient, method: str, path: str, body: Mapping[str, object] | None = None
) -> dict[str, object]:
    """Send a request that must succeed.

    Returns:
        The answer.
    """
    status, text = call(client, method, path, body)
    assert status in {200, 201}, text
    return document(text)


def _code() -> str:
    """Return a new code."""
    return f"c{uuid4().hex[:10]}"
