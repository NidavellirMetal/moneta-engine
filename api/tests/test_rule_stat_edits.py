"""A change after the confirmation counts against the rule, once."""

from fastapi.testclient import TestClient

from feedback_support import counts, relabelled_part, rule_for, ruled_rows, txn_ids
from import_support import _household
from ledger_support import call
from pipeline_support import confirm, merchant


def test_a_later_change_of_labels_is_one_override(account: tuple[TestClient, str]) -> None:
    """A note keeps the rule on the line; the change after it is counted once."""
    shop = merchant()
    with _household(account) as (client, _name, account_id):
        rule_id = rule_for(client, shop, "casa")
        (row,) = ruled_rows(client, account_id, shop, 1)
        status, text = confirm(client, row)
        assert status == 200, text
        path = f"/api/v1/transactions/{txn_ids(text)[0]}/allocations"
        for changes in (
            {"note": "oferta"},
            {"category_code": "alimentacao"},
            {"category_code": "casa"},
        ):
            sent: dict[str, object] = {"allocations": relabelled_part(row, **changes)}
            status, text = call(client, "PUT", path, sent)
            assert status == 200, text
        assert counts(rule_id) == (1, 1)


def test_a_bulk_change_of_labels_counts_each_line_once(
    account: tuple[TestClient, str],
) -> None:
    """Tags are no override, and neither is a second change of the same lines."""
    shop = merchant()
    with _household(account) as (client, _name, account_id):
        rule_id = rule_for(client, shop, "casa")
        lines: list[str] = []
        for row in ruled_rows(client, account_id, shop, 2):
            status, text = confirm(client, row)
            assert status == 200, text
            lines += txn_ids(text)
        path = "/api/v1/transactions:bulk-update"
        tagged: dict[str, object] = {"ids": lines, "tags": []}
        assert call(client, "POST", path, tagged)[0] == 200
        assert counts(rule_id) == (2, 0)
        for category in ("alimentacao", "casa"):
            body: dict[str, object] = {"ids": lines, "category_code": category}
            status, text = call(client, "POST", path, body)
            assert status == 200, text
        assert counts(rule_id) == (2, 2)


def test_a_reverted_import_takes_its_counts_back(account: tuple[TestClient, str]) -> None:
    """Hits and overrides of the removed lines are subtracted."""
    shop = merchant()
    with _household(account) as (client, _name, account_id):
        rule_id = rule_for(client, shop, "casa")
        kept, changed = ruled_rows(client, account_id, shop, 2)
        assert confirm(client, kept)[0] == 200
        assert confirm(client, changed, category="alimentacao")[0] == 200
        path = f"/api/v1/imports/{kept['batch_id']}:revert"
        status, text = call(client, "POST", path, {})
        assert status == 200, text
        assert counts(rule_id) == (0, 0)
