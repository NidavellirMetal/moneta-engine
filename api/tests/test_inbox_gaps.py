"""Fees that follow an edited purchase, inbox filters, rule run pages, and alias patterns."""

from datetime import date
from uuid import uuid4

from fastapi.testclient import TestClient

from import_support import _household
from ledger_support import call, code_of, told
from moneta.schemas.reclassify import RunPage
from moneta.schemas.reference import AliasView
from moneta.schemas.staging import EditedRowView, ProposalView, RowPage, RowView
from pipeline_support import Line, confirm, merchant, staged


def test_a_fee_follows_an_edit_of_its_purchase_at_once(account: tuple[TestClient, str]) -> None:
    """The fee used to keep the old labels until the worker ran."""
    with _household(account) as (client, _name, account_id):
        bought, fee = staged(client, account_id, _abroad())
        edited = _edited(client, bought, -1000, "casa")
        assert _labels(edited) == [("casa", -1000)]
        (followed,) = edited.followed
        assert (followed.id, followed.edited, _labels(followed)) == (
            fee["id"],
            False,
            [("casa", -10)],
        )
        assert followed.proposal_hash != fee["proposal_hash"]
        rows = [row.model_dump(mode="json") for row in (edited, followed)]
        status, text = confirm(client, rows[0], members=[rows[1]])
        assert status == 200, text


def test_a_fee_that_a_person_edited_keeps_its_labels(account: tuple[TestClient, str]) -> None:
    """Only what the purchase gave is replaced."""
    with _household(account) as (client, _name, account_id):
        bought, fee = staged(client, account_id, _abroad())
        assert _edited(client, fee, -10, "varias").followed == []
        assert _edited(client, bought, -1000, "casa").followed == []


def test_the_inbox_is_searched_without_accents_and_without_warnings(
    account: tuple[TestClient, str],
) -> None:
    """`possible_duplicate=false` used to be ignored."""
    shop = merchant()
    with _household(account) as (client, _name, account_id):
        first = Line(date(2024, 3, 4), f"COMPRA {shop} CAFÉ", -700)
        staged(client, account_id, [first])
        base = f"/api/v1/staging/rows?account_ids={account_id}"
        assert len(told(client, f"{base}&q=café", RowPage).items) == 1
        assert len(told(client, f"{base}&q=cafe", RowPage).items) == 1
        assert len(told(client, f"{base}&possible_duplicate=false", RowPage).items) == 1
        assert told(client, f"{base}&possible_duplicate=true", RowPage).items == []


def test_an_alias_pattern_is_checked(account: tuple[TestClient, str]) -> None:
    """A pattern that could never match is refused, and a plain text is not a pattern."""
    body: dict[str, object] = {"pattern": "LOJA(?=X)", "is_regex": True, "canonical": "Loja"}
    path = "/api/v1/merchant-aliases"
    with _household(account) as (client, _name, _account_id):
        status, text = call(client, "POST", path, body)
        assert (status, code_of(text)) == (422, "invalid_regex")
        status, text = call(client, "POST", path, {**body, "is_regex": False})
        assert status == 201, text
        alias = f"{path}/{AliasView.model_validate_json(text).id}"
        status, text = call(client, "PATCH", alias, body)
        assert (status, code_of(text)) == (422, "invalid_regex")
        assert call(client, "DELETE", alias, None)[0] == 204


def test_the_rule_run_lists_declare_their_page(account: tuple[TestClient, str]) -> None:
    """A page size that is no number is refused instead of ignored."""
    path = "/api/v1/reclassify-runs"
    with _household(account) as (client, _name, _account_id):
        assert len(told(client, f"{path}?limit=1", RunPage).items) <= 1
        assert call(client, "GET", f"{path}?limit=x", None)[0] == 422
        assert call(client, "GET", f"{path}?cursor=x", None)[0] == 422
        missing = f"{path}/{uuid4()}/items?scope_change=true"
        assert call(client, "GET", missing, None)[0] == 404


def _abroad() -> list[Line]:
    """A foreign purchase and its conversion fee.

    Returns:
        The lines.
    """
    day = date(2024, 3, 30)
    bought = Line(day, f"COMPRA {merchant()}", -1000, "11,00USD")
    return [bought, Line(day, "TAXA DE CONVERSAO", -10)]


def _edited(
    client: TestClient, row: dict[str, object], amount: int, category: str
) -> EditedRowView:
    """Give a row one part in the joint scope.

    Returns:
        The answer.
    """
    part = {
        "scope_code": "joint",
        "category_code": category,
        "amount_minor": amount,
        "source": "manual",
    }
    path = f"/api/v1/staging/rows/{row['id']}"
    status, text = call(client, "PATCH", path, {"allocations": [part]})
    assert status == 200, text
    return EditedRowView.model_validate_json(text)


def _labels(row: RowView) -> list[tuple[str | None, int]]:
    """Read the category and the amount of each part.

    Returns:
        The pairs.
    """
    assert isinstance(row.proposal, ProposalView)
    return [(part.category_code, part.amount_minor) for part in row.proposal.allocations]
