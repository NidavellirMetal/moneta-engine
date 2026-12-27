"""A rule counts the confirmations that kept its proposal and those that changed it."""

from uuid import UUID

from fastapi.testclient import TestClient

from auth_support import csrf
from feedback_support import counts, relabelled_part, rule_for, ruled_rows
from import_support import _household
from json_support import document, nested
from ledger_support import call
from moneta.models import RuleStat
from pipeline_support import confirm, merchant, session
from reclassify_support import accept, perform, preview, window


def test_a_kept_proposal_is_a_hit(account: tuple[TestClient, str]) -> None:
    """Each line counts once, and the time of the hit is kept."""
    shop = merchant()
    with _household(account) as (client, _name, account_id):
        rule_id = rule_for(client, shop, "casa")
        for row in ruled_rows(client, account_id, shop, 2):
            assert confirm(client, row)[0] == 200
        assert counts(rule_id) == (2, 0)
        with session() as db:
            assert db.get_one(RuleStat, UUID(rule_id)).last_hit_at is not None


def test_a_changed_proposal_is_an_override_and_a_note_is_not(
    account: tuple[TestClient, str],
) -> None:
    """Only the labels and the amounts of the parts count."""
    shop = merchant()
    with _household(account) as (client, _name, account_id):
        rule_id = rule_for(client, shop, "casa")
        changed, noted = ruled_rows(client, account_id, shop, 2)
        assert confirm(client, changed, category="alimentacao")[0] == 200
        assert counts(rule_id) == (0, 1)
        path = f"/api/v1/staging/rows/{noted['id']}"
        body: dict[str, object] = {"allocations": relabelled_part(noted, note="oferta")}
        status, text = call(client, "PATCH", path, body)
        assert status == 200, text
        status, text = call(client, "GET", f"/api/v1/staging/rows?batch_id={noted['batch_id']}")
        assert status == 200, text
        assert confirm(client, _only(text))[0] == 200
        assert counts(rule_id) == (1, 1)


def _only(text: str) -> dict[str, object]:
    """Return the one pending row of a page."""
    items = document(text)["items"]
    assert isinstance(items, list)
    (row,) = [nested(item) for item in items if nested(item)["status"] == "pending"]
    return row


def test_an_apply_run_and_its_undo_are_no_override(account: tuple[TestClient, str]) -> None:
    """A rule that rewrites a confirmed line says nothing about the rule that proposed it."""
    shop = merchant()
    with _household(account) as (client, _name, account_id):
        first = rule_for(client, shop, "casa")
        (row,) = ruled_rows(client, account_id, shop, 1)
        assert confirm(client, row)[0] == 200
        second = rule_for(client, shop, "alimentacao")
        status, text = preview(client, window(second, account_id))
        assert status == 201, text
        run = document(text)
        run_id = str(run["id"])
        status, text = accept(
            client, run_id, str(run["result_hash"]), {"accept_label_changes": True}
        )
        assert status == 202, text
        perform(run_id)
        sent = client.post(f"/api/v1/reclassify-runs/{run_id}:revert", headers=csrf(client))
        assert '"reverted":1' in sent.text.replace(" ", ""), sent.text
        assert (counts(first), counts(second)) == ((1, 0), (0, 0))
