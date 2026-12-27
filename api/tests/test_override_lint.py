"""The high-override finding lists the corrections that people made most often."""

from datetime import UTC, datetime

from fastapi.testclient import TestClient

from feedback_support import rule_for, ruled_rows
from import_support import _household
from ledger_support import told
from moneta.jobs.diagnostics import run_lint
from moneta.schemas.rule_tools import FindingPage
from moneta.schemas.rules import RuleView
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
        with session() as db:
            run_lint(db, datetime.now(UTC))
            db.commit()
        assert "high_override" in told(client, f"/api/v1/rules/{rule_id}", RuleView).lint_codes
        assert [item.split("/")[1] for item in _finding(client, rule_id)] == [
            "alimentacao",
            "saude",
            "entretenimento",
        ]


def _finding(client: TestClient, rule_id: str) -> list[str]:
    """Read what the rule's high-override finding names.

    Returns:
        The references.
    """
    page = told(client, "/api/v1/rules:lint?limit=200", FindingPage)
    named = [item for item in page.items if (item.rule_id, item.code) == (rule_id, "high_override")]
    return named[0].detail.refs
