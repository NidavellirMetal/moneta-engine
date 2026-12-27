"""When a fee is written, and that an apply and its revert take it along."""

from fastapi.testclient import TestClient

from ledger_support import put_parts
from reclassify_support import rule
from rule_lifecycle_support import _category
from run_support import amounts, applied, cash, fee_of, labelled, line, opened, reverted, shown


def test_a_note_on_the_purchase_leaves_the_fee_alone(account: tuple[TestClient, str]) -> None:
    """The same labels again write nothing on the fee."""
    with cash(account) as (client, cash_id):
        purchase = line(client, cash_id, -10000)
        fee = fee_of(client, cash_id, purchase)

        status, text = put_parts(client, purchase, [labelled(-10000, "varias", note="nota")])

        assert status == 200, text
        assert shown(client, fee)[0]["source"] == "manual"


def test_a_fee_follows_an_apply_and_its_revert(account: tuple[TestClient, str]) -> None:
    """The preview leaves the fee out, the write takes it along, and the revert puts it back."""
    with cash(account) as (client, cash_id):
        purchase = line(client, cash_id, -10000)
        fee = fee_of(client, cash_id, purchase)
        before = amounts(client, fee)
        code, category_id = _category(client)
        run = opened(client, cash_id, rule(client, code, "joint", None))
        counts = run["counts"]
        assert isinstance(counts, dict)
        assert (counts["would_change"], counts["skipped_linked"]) == (1, 1)

        run_id = applied(client, run)
        assert amounts(client, fee) == [(category_id, -100)]

        assert reverted(client, run_id) == {"reverted": 1, "skipped_modified": 0}
        assert amounts(client, fee) == before
