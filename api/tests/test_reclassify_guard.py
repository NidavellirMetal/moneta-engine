"""What a rule run must not lose: later edits, tags, notes, scopes, and splits."""

from collections.abc import Mapping
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from import_support import _object
from ledger_support import call, put_parts
from moneta.models import ReclassifyRun
from reclassify_support import perform, rule
from rule_lifecycle_support import _category
from run_support import (
    amounts,
    applied,
    cash,
    labelled,
    line,
    opened,
    queued,
    reverted,
    shown,
    tag,
)
from test_transaction_attest import _scope
from test_worker import _db


def test_an_edit_between_accept_and_write_survives(account: tuple[TestClient, str]) -> None:
    """The person edits one of two accepted lines while the job waits."""
    with cash(account) as (client, cash_id):
        edited, other = line(client, cash_id, -1000), line(client, cash_id, -2000)
        (code, category_id), (own, own_id) = _category(client), _category(client)
        run_id = queued(client, opened(client, cash_id, rule(client, code, "joint", None)))
        status, text = put_parts(client, edited, [labelled(-1000, own)])
        assert status == 200, text

        perform(run_id)

        assert amounts(client, edited) == [(own_id, -1000)]
        assert amounts(client, other) == [(category_id, -2000)]
        found = client.get(f"/api/v1/reclassify-runs/{run_id}").json()
        assert (found["status"], found["counts"]["skipped_modified"]) == ("applied", 1)
        assert reverted(client, run_id) == {"reverted": 1, "skipped_modified": 0}


def test_a_tag_added_between_accept_and_write_survives(account: tuple[TestClient, str]) -> None:
    """The labels are as the preview read them, but the tag is new."""
    with cash(account) as (client, cash_id):
        txn_id = line(client, cash_id, -1000)
        name, tag_id = tag(client)
        code, _category_id = _category(client)
        run_id = queued(client, opened(client, cash_id, rule(client, code, "joint", None)))
        body = {"ids": [txn_id], "add_tags": [name]}
        status, text = call(client, "POST", "/api/v1/transactions:bulk-update", body)
        assert status == 200, text

        perform(run_id)

        assert shown(client, txn_id)[0]["tags"] == [tag_id]


def test_tags_and_notes_survive_an_apply_and_its_revert(account: tuple[TestClient, str]) -> None:
    """A rule replaces the labels, not what a person wrote."""
    with cash(account) as (client, cash_id):
        name, tag_id = tag(client)
        written = labelled(-1000, "varias", tags=[name], note="nota teste")
        txn_id = line(client, cash_id, -1000, written)
        code, category_id = _category(client)
        before = shown(client, txn_id)[0]

        run_id = applied(client, opened(client, cash_id, rule(client, code, "joint", None)))
        after = shown(client, txn_id)[0]
        assert (after["category_id"], after["source"]) == (category_id, "rule")
        assert (after["tags"], after["note"]) == ([tag_id], "nota teste")

        reverted(client, run_id)
        assert _without_id(shown(client, txn_id)[0]) == _without_id(before)


def test_a_split_that_becomes_one_part_keeps_both_notes(account: tuple[TestClient, str]) -> None:
    """Two parts become one, which carries the notes of both."""
    with cash(account) as (client, cash_id):
        parts = [labelled(-600, "varias", note="uma"), labelled(-400, "varias", note="outra")]
        txn_id = line(client, cash_id, -1000, *parts)
        code, _category_id = _category(client)

        applied(client, opened(client, cash_id, rule(client, code, "joint", None)))

        assert [item["note"] for item in shown(client, txn_id)] == ["uma / outra"]


def test_a_rule_without_a_scope_keeps_the_scope(account: tuple[TestClient, str]) -> None:
    """The line stays where it is. A line in two scopes is left out, for the person to decide."""
    with cash(account) as (client, cash_id):
        scope, scope_id = _scope(client)
        single = line(client, cash_id, -1000, labelled(-1000, "varias", scope_code=scope))
        parts = [labelled(-700, "varias", scope_code=scope), labelled(-400, "varias")]
        line(client, cash_id, -1100, *parts)
        code, _category_id = _category(client)
        run = opened(client, cash_id, _rule(client, {"type": "classify", "category_code": code}))
        counts = run["counts"]
        assert isinstance(counts, dict)
        assert (counts["would_change"], counts["scope_changes"]) == (1, 0)

        applied(client, run)

        assert shown(client, single)[0]["scope_id"] == scope_id


def test_a_split_rule_is_previewed_with_its_template(account: tuple[TestClient, str]) -> None:
    """The template of the rule divides the registered line."""
    with cash(account) as (client, cash_id):
        txn_id = line(client, cash_id, -1000)
        (one, one_id), (two, two_id) = _category(client), _category(client)
        parts = [
            {"part": "ratio", "weight": 1, "scope_code": "joint", "category_code": code}
            for code in (one, two)
        ]
        body = {"name": f"modelo {uuid4().hex[:8]}", "parts": parts}
        status, text = call(client, "POST", "/api/v1/split-templates", body)
        assert status == 201, text
        action = {"type": "split", "template_id": str(_object(text)["id"])}

        applied(client, opened(client, cash_id, _rule(client, action)))

        assert amounts(client, txn_id) == [(one_id, -500), (two_id, -500)]


def test_every_rule_and_the_history_decide_together(account: tuple[TestClient, str]) -> None:
    """Without a rule, three equal earlier lines relabel the odd one, which does not vote."""
    with cash(account) as (client, cash_id):
        code, category_id = _category(client)
        odd = line(client, cash_id, -1000)
        for more in range(1, 10):
            line(client, cash_id, -1000 - more, labelled(-1000 - more, code))
        run = opened(client, cash_id, None)
        counts = run["counts"]
        assert isinstance(counts, dict)
        assert (counts["would_change"], counts["unchanged"]) == (1, 9)

        applied(client, run)

        assert shown(client, odd)[0]["category_id"] == category_id
        assert shown(client, odd)[0]["source"] == "history"


def test_a_failed_run_can_be_undone(account: tuple[TestClient, str]) -> None:
    """A run that stopped after its first lines is reverted like a finished one."""
    with cash(account) as (client, cash_id):
        txn_id = line(client, cash_id, -1000)
        before = amounts(client, txn_id)
        code, _category_id = _category(client)
        run_id = applied(client, opened(client, cash_id, rule(client, code, "joint", None)))
        with _db() as db:
            db.get_one(ReclassifyRun, UUID(run_id)).status = "failed"

        assert reverted(client, run_id)["reverted"] == 1
        assert amounts(client, txn_id) == before


def test_scope_changes_are_found_past_the_first_page(account: tuple[TestClient, str]) -> None:
    """A page of scope changes is not cut short by the label changes between them."""
    with cash(account) as (client, cash_id):
        scope, _scope_id = _scope(client)
        for more in range(1, 5):
            line(client, cash_id, -1000 - more)
        moving = {line(client, cash_id, -1000, labelled(-1000, "varias", scope_code=scope))}
        code, _category_id = _category(client)
        run = opened(client, cash_id, rule(client, code, "joint", None))
        path = f"/api/v1/reclassify-runs/{run['id']}/items?scope_change=true&limit=1"

        page = client.get(path).json()

        assert {item["txn_id"] for item in page["items"]} == moving
        assert page["next_cursor"] is None


def _rule(client: TestClient, action: Mapping[str, object]) -> str:
    """Save a rule for the synthetic merchant.

    Returns:
        The rule id.
    """
    body: dict[str, object] = {
        "name": f"regra {uuid4().hex[:8]}",
        "description": None,
        "match": {"all": [{"field": "description", "op": "contains", "value": "LOJA TESTE"}]},
        "action": dict(action),
        "enabled": True,
    }
    status, text = call(client, "POST", "/api/v1/rules", body)
    assert status == 201, text
    return str(_object(text)["id"])


def _without_id(part: dict[str, object]) -> dict[str, object]:
    """Leave out the id, which every write renews.

    Returns:
        The other fields.
    """
    return {key: value for key, value in part.items() if key != "id"}
