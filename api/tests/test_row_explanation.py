"""A staged row says why it was proposed."""

from uuid import UUID

from fastapi.testclient import TestClient

from auth_support import database
from import_support import _CSV, _household
from json_support import document
from ledger_support import call
from moneta.models import ImportRow
from rule_lifecycle_support import _archive, _saved
from staging_flow import _rows, _stage

_SEEN: dict[str, object] = {
    "step": "model",
    "model_version": "synthetic-1",
    "history": {"count": 12, "share": "0.750"},
    "model": {"scopes": [["joint", "0.900"]], "labels": [["casa", "0.620"]]},
}


def test_a_row_decided_by_a_rule_names_it(account: tuple[TestClient, str]) -> None:
    """The stored step and rule id arrive with the rule's name."""
    with _household(account) as (client, _name, account_id):
        rule_id, saved = _saved(client)
        try:
            row = _rows(client, _stage(client, account_id, _CSV.encode()))[0]
        finally:
            _archive(client, rule_id)
        why = _why(row)
        assert (why["step"], why["rule_id"]) == ("rule", rule_id)
        assert why["rule_name"] == document(saved)["name"]
        assert _proposal(row)["needs_split_hint"] is False


def test_the_history_and_the_model_are_sent_as_stored(account: tuple[TestClient, str]) -> None:
    """The count, the share, and the model's best three are not recomputed."""
    with _household(account) as (client, _name, account_id):
        batch = _stage(client, account_id, _CSV.encode())
        _store(str(_rows(client, batch)[0]["id"]), _SEEN)
        assert _why(_rows(client, batch)[0]) == _SEEN
        _store(str(_rows(client, batch)[0]["id"]), None)
        assert _rows(client, batch)[0]["explanation"] is None


def test_a_row_a_person_edited_leads_with_manual(account: tuple[TestClient, str]) -> None:
    """The edit answers with the same view, and the suggestions stay."""
    with _household(account) as (client, _name, account_id):
        batch = _stage(client, account_id, _CSV.encode())
        row = _rows(client, batch)[0]
        _store(str(row["id"]), _SEEN)
        parts = _proposal(row)["allocations"]
        assert isinstance(parts, list)
        path = f"/api/v1/staging/rows/{row['id']}"
        status, text = call(client, "PATCH", path, {"allocations": parts})
        assert status == 200, text
        assert document(text)["explanation"] == _SEEN | {"step": "manual"}
        assert _why(_rows(client, batch)[0]) == _SEEN | {"step": "manual"}


def _why(row: dict[str, object]) -> dict[str, object]:
    """The explanation of a row."""
    found = row["explanation"]
    assert isinstance(found, dict)
    return {str(key): value for key, value in found.items()}


def _proposal(row: dict[str, object]) -> dict[str, object]:
    """The proposal of a row."""
    found = row["proposal"]
    assert isinstance(found, dict)
    return {str(key): value for key, value in found.items()}


def _store(row_id: str, explanation: dict[str, object] | None) -> None:
    """Replace what was stored when the row was proposed."""
    with database() as db:
        db.get_one(ImportRow, UUID(row_id)).explanation = explanation
