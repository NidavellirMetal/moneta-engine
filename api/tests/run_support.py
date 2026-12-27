"""Lines, fees, and applied previews for the reclassify tests. Synthetic rows only."""

from collections.abc import Iterator
from contextlib import contextmanager
from uuid import uuid4

from fastapi.testclient import TestClient

from auth_support import csrf
from import_support import _household, _object
from ledger_support import call, cash_body, part
from reclassify_support import accept, perform, preview, window
from staging_flow import _cash, _drop

type Parts = list[dict[str, object]]


@contextmanager
def cash(account: tuple[TestClient, str]) -> Iterator[tuple[TestClient, str]]:
    """Sign in and open a cash account, which is removed afterwards.

    Yields:
        The client and the account id.
    """
    with _household(account) as (client, _name, _account_id):
        cash_id = _cash(client)
        try:
            yield client, cash_id
        finally:
            _drop(cash_id)


def line(client: TestClient, cash_id: str, amount: int, *parts: dict[str, object]) -> str:
    """Register one purchase. Without parts it is joint and `varias`.

    Returns:
        The transaction id.
    """
    body = cash_body(cash_id, amount)
    body["description"] = "COMPRA LOJA TESTE"
    body["allocations"] = list(parts) or [part(amount)]
    status, text = call(client, "POST", "/api/v1/transactions", body)
    assert status == 201, text
    return str(_object(text)["id"])


def fee_of(client: TestClient, cash_id: str, purchase: str, *parts: dict[str, object]) -> str:
    """Register a conversion fee of 1.00 and link it to its purchase.

    Returns:
        The transaction id.
    """
    body = cash_body(cash_id, -100)
    body["description"] = "TAXA TESTE"
    body["allocations"] = list(parts) or [part(-100)]
    status, text = call(client, "POST", "/api/v1/transactions", body)
    assert status == 201, text
    fee = str(_object(text)["id"])
    path = f"/api/v1/transactions/{fee}/links"
    linked, text = call(client, "POST", path, {"to_txn_id": purchase, "link_type": "fx_fee"})
    assert linked == 201, text
    return fee


def labelled(amount: int, category: str, **more: object) -> dict[str, object]:
    """One joint part with a category.

    Returns:
        The allocation.
    """
    return {**part(amount), "category_code": category, **more}


def shown(client: TestClient, txn_id: str) -> Parts:
    """Read the parts of a line.

    Returns:
        The allocations, in position order.
    """
    found = client.get(f"/api/v1/transactions/{txn_id}").json()["allocations"]
    assert isinstance(found, list)
    return found


def amounts(client: TestClient, txn_id: str) -> list[tuple[object, object]]:
    """Read the category and the amount of each part.

    Returns:
        One pair for each part.
    """
    return [(item["category_id"], item["amount_minor"]) for item in shown(client, txn_id)]


def opened(client: TestClient, cash_id: str, rule_id: str | None) -> dict[str, object]:
    """Preview one rule, or every rule and the history, on lines entered by hand.

    Returns:
        The preview.
    """
    body = window(rule_id, cash_id, manual=True)
    if rule_id is None:
        body["kind"] = "ruleset"
    status, text = preview(client, body)
    assert status == 201, text
    return _object(text)


def queued(client: TestClient, run: dict[str, object]) -> str:
    """Accept every label change of a preview. The write is still to come.

    Returns:
        The run id.
    """
    run_id = str(run["id"])
    status, text = accept(client, run_id, str(run["result_hash"]), {"accept_label_changes": True})
    assert status == 202, text
    return run_id


def applied(client: TestClient, run: dict[str, object]) -> str:
    """Accept every label change of a preview, and write it.

    Returns:
        The run id.
    """
    run_id = queued(client, run)
    perform(run_id)
    return run_id


def reverted(client: TestClient, run_id: str) -> dict[str, object]:
    """Undo a run.

    Returns:
        The counts.
    """
    sent = client.post(f"/api/v1/reclassify-runs/{run_id}:revert", headers=csrf(client))
    assert sent.status_code == 200, sent.text
    return _object(sent.text)


def tag(client: TestClient) -> tuple[str, str]:
    """Create a tag.

    Returns:
        The name and the id.
    """
    name = f"t{uuid4().hex[:8]}"
    status, text = call(client, "POST", "/api/v1/tags", {"name": name, "kind": "event"})
    assert status == 201, text
    return name, str(_object(text)["id"])
