"""Rules and split templates follow a subcategory or a tag that changes its name."""

from collections.abc import Mapping
from uuid import uuid4

from fastapi.testclient import TestClient

from import_support import _CSV, _household
from json_support import document, documents, nested
from ledger_support import call, told
from moneta.models import ImportRow
from moneta.rules.row_labels import changed, labels_of
from moneta.schemas.rules import RevisionList
from moneta.staging.renamed import _store
from pipeline_support import parts
from rule_lifecycle_support import _archive, _category, _rule, _sub
from staging_flow import _pending, _stage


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


def test_an_edited_row_follows_a_merge(account: tuple[TestClient, str]) -> None:
    """The row used to keep the code of a subcategory that was gone, and its confirm was refused."""
    with _household(account) as (client, _name, account_id):
        category, category_id = _category(client)
        old, new = _code(), _code()
        _old, source = _sub(client, category_id, old)
        _new, target = _sub(client, category_id, new)
        row = _edited(client, account_id, {"category_code": category, "subcategory_code": old})
        _ok(client, "POST", f"/api/v1/subcategories/{source}:merge", {"into_id": target})
        _confirmed(client, row, {"subcategory_code": new})


def test_a_skipped_row_follows_a_new_tag_name(account: tuple[TestClient, str]) -> None:
    """The row is as it would be if the person had never put it aside."""
    with _household(account) as (client, _name, account_id):
        old, new = f"Férias {_code()}", f"Viagem {_code()}"
        tag = _ok(client, "POST", "/api/v1/tags", {"name": old, "kind": "trip"})
        row = _edited(client, account_id, {"tags": [old]})
        _ok(client, "POST", "/api/v1/staging/rows:skip", {"row_ids": [row], "reason": "other"})
        _ok(client, "PATCH", f"/api/v1/tags/{tag['id']}", {"name": new, "kind": "trip"})
        _ok(client, "POST", f"/api/v1/staging/rows/{row}:reopen")
        _confirmed(client, row, {"tags": [new]})


def test_only_new_labels_count_as_a_correction() -> None:
    """A rename is no decision about the rule that proposed the row."""
    part = {"scope_code": "joint", "category_code": "casa", "subcategory_code": "a"}
    for proposed, corrected in (("a", False), ("b", True)):
        first = ImportRow(proposal={"allocations": [{**part, "subcategory_code": proposed}]})
        row = ImportRow(
            proposal={"allocations": [part]}, explanation={"proposed": labels_of(first)}
        )
        _store(row, [{**part, "subcategory_code": "c"}])
        assert changed(row) is corrected


def _edited(client: TestClient, account_id: str, labels: Mapping[str, object]) -> str:
    """Stage one line and give it these labels by hand.

    Returns:
        The id of the row.
    """
    row = _pending(client, _stage(client, account_id, _CSV.encode()))
    (whole,) = parts(row)
    _ok(
        client,
        "PATCH",
        f"/api/v1/staging/rows/{row['id']}",
        {"allocations": [{**whole, **labels}]},
    )
    return str(row["id"])


def _confirmed(client: TestClient, row_id: str, labels: Mapping[str, object]) -> None:
    """Confirm the row as the inbox shows it, and expect these labels."""
    listed = _ok(client, "GET", "/api/v1/staging/rows?status=pending&limit=200")
    (row,) = [item for item in documents(listed["items"]) if item["id"] == row_id]
    (whole,) = parts(row)
    assert {**whole, **labels} == whole
    body = {"allocations": [whole], "proposal_hash": row["proposal_hash"]}
    _ok(client, "POST", f"/api/v1/staging/rows/{row_id}:confirm", body)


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
