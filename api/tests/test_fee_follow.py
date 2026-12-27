"""A conversion fee follows its purchase, whichever way the purchase is relabelled."""

from fastapi.testclient import TestClient

from ledger_support import bulk, put_parts
from rule_lifecycle_support import _category
from run_support import amounts, cash, fee_of, labelled, line, shown


def test_a_fee_takes_the_ratio_of_a_split_purchase(account: tuple[TestClient, str]) -> None:
    """Three quarters of the purchase in one category puts three quarters of the fee there."""
    with cash(account) as (client, cash_id):
        purchase = line(client, cash_id, -10000)
        fee = fee_of(client, cash_id, purchase)
        (one, one_id), (two, two_id) = _category(client), _category(client)

        status, text = put_parts(client, purchase, [labelled(-7500, one), labelled(-2500, two)])

        assert status == 200, text
        assert amounts(client, fee) == [(one_id, -75), (two_id, -25)]
        assert {item["source"] for item in shown(client, fee)} == {"inherited"}
        found = client.get(f"/api/v1/transactions/{fee}").json()
        assert "follow" in {event["action"] for event in found["audit"]}


def test_a_bulk_change_takes_the_fee_along_and_keeps_its_note(
    account: tuple[TestClient, str],
) -> None:
    """The fee is not selected, gets the category, and keeps what a person wrote on it."""
    with cash(account) as (client, cash_id):
        purchase = line(client, cash_id, -10000)
        fee = fee_of(client, cash_id, purchase, labelled(-100, "varias", note="viagem teste"))
        code, category_id = _category(client)

        status, text = bulk(client, {"ids": [purchase], "category_code": code})

        assert status == 200, text
        assert amounts(client, fee) == [(category_id, -100)]
        assert shown(client, fee)[0]["note"] == "viagem teste"


def test_a_fee_with_labels_of_its_own_stays(account: tuple[TestClient, str]) -> None:
    """A person put the fee somewhere else, so it no longer follows."""
    with cash(account) as (client, cash_id):
        purchase = line(client, cash_id, -10000)
        (own, own_id), (code, _category_id) = _category(client), _category(client)
        fee = fee_of(client, cash_id, purchase, labelled(-100, own))

        status, text = bulk(client, {"ids": [purchase], "category_code": code})

        assert status == 200, text
        assert amounts(client, fee) == [(own_id, -100)]


def test_a_fee_changed_with_its_purchase_is_changed_once(
    account: tuple[TestClient, str],
) -> None:
    """A selected fee is relabelled as asked, and does not follow as well."""
    with cash(account) as (client, cash_id):
        purchase = line(client, cash_id, -10000)
        fee = fee_of(client, cash_id, purchase)
        code, category_id = _category(client)

        status, text = bulk(client, {"ids": [purchase, fee], "category_code": code})

        assert status == 200, text
        assert amounts(client, fee) == [(category_id, -100)]
        found = client.get(f"/api/v1/transactions/{fee}").json()
        assert "follow" not in {event["action"] for event in found["audit"]}
