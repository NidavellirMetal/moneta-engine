"""The high-override finding lists the corrections that people made most often."""

from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlalchemy import select

from feedback_support import rule_for, ruled_rows
from import_support import _household
from moneta.jobs.diagnostics import run_lint
from moneta.models import RuleLint
from pipeline_support import confirm, merchant, session

_CHOICES = (
    "alimentacao",
    "saude",
    "alimentacao",
    "entretenimento",
    "saude",
    "alimentacao",
    "transportes",
)


def test_the_three_most_common_corrections_are_named(
    account: tuple[TestClient, str],
) -> None:
    """Five hits, then seven overrides of four kinds name the three most frequent."""
    shop = merchant()
    with _household(account) as (client, _name, account_id):
        rule_id = rule_for(client, shop, "casa")
        choices = (None,) * 5 + _CHOICES
        rows = ruled_rows(client, account_id, shop, len(choices))
        for row, category in zip(rows, choices, strict=True):
            status, text = confirm(client, row, category=category)
            assert status == 200, text
        refs = _finding(rule_id)
        assert [str(item).split("/")[1] for item in refs] == [
            "alimentacao",
            "saude",
            "entretenimento",
        ]


def _finding(rule_id: str) -> list[object]:
    """Run the lint and read what the rule's high-override finding names.

    Returns:
        The references.
    """
    with session() as db:
        run_lint(db, datetime.now(UTC))
        stmt = select(RuleLint).where(RuleLint.rule_id == rule_id, RuleLint.code == "high_override")
        refs = db.scalars(stmt).one().detail["refs"]
        db.rollback()
    assert isinstance(refs, list)
    return refs
