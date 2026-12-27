"""Rules, their counters, and lines that a rule proposes. Synthetic data only."""

from datetime import date
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from json_support import document
from moneta.models import RuleStat
from pipeline_support import Line, parts, post, proposal, session, staged


def rule_for(client: TestClient, shop: str, category: str) -> str:
    """Save a classify rule for one shop.

    Returns:
        The rule id.
    """
    body: dict[str, object] = {
        "name": f"regra {uuid4().hex[:8]}",
        "description": None,
        "match": {"all": [{"field": "description", "op": "contains", "value": shop}]},
        "action": {"type": "classify", "category_code": category, "tags": []},
        "enabled": True,
    }
    return str(post(client, "/api/v1/rules", body)["id"])


def ruled_rows(
    client: TestClient, account_id: str, shop: str, count: int
) -> list[dict[str, object]]:
    """Upload purchases of a shop that a rule labels.

    Returns:
        The rows, each proposed by the rule.
    """
    lines = [Line(date(2024, 5, day + 1), f"COMPRA {shop}", -700 - day) for day in range(count)]
    rows = staged(client, account_id, lines)
    assert [proposal(row)["source"] for row in rows] == ["rule"] * count
    return rows


def counts(rule_id: str) -> tuple[int, int]:
    """Read the counters of a rule.

    Returns:
        Hits and overrides.
    """
    with session() as db:
        found = db.get_one(RuleStat, UUID(rule_id))
        return found.hits_total, found.overridden_total


def relabelled_part(row: dict[str, object], **changes: object) -> list[dict[str, object]]:
    """Copy the parts of a staged row with some fields replaced.

    Returns:
        The parts.
    """
    return [{**part, **changes} for part in parts(row)]


def txn_ids(text: str) -> list[str]:
    """Read the registered ids of a confirmation.

    Returns:
        Them.
    """
    found = document(text)["txn_ids"]
    assert isinstance(found, list)
    return [str(item) for item in found]
