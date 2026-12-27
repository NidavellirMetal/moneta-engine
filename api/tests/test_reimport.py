"""A reverted file can be imported again, whatever its format."""

from fastapi.testclient import TestClient

from import_support import _CSV, _household
from json_support import document
from ledger_support import call, code_of
from moneta_ingest.synthetic_books import _sample
from moneta_ingest.synthetic_pdf import sample_statement
from revert_support import revert
from staging_flow import _confirm, _rows
from statement_support import card_household
from upload_support import send_file


def test_a_csv_is_imported_again_after_a_revert(account: tuple[TestClient, str]) -> None:
    """The second import stages what the first did."""
    with _household(account) as (client, _name, account_id):
        _round_trip(client, account_id, _CSV.encode(), "mov.csv")


def test_a_workbook_is_imported_again_after_a_revert(account: tuple[TestClient, str]) -> None:
    """The same holds for the bank workbook."""
    with _household(account) as (client, _name, account_id):
        _round_trip(client, account_id, _sample(), "mov.xls")


def test_a_card_statement_is_imported_again_after_a_revert(
    account: tuple[TestClient, str],
) -> None:
    """The statement and its cashback do not hold the file back."""
    with card_household(account) as (client, _checking, card):
        _round_trip(client, card, sample_statement(), "statement.pdf")


def _round_trip(client: TestClient, account_id: str, data: bytes, name: str) -> None:
    """Import, confirm one line, revert, and import again."""
    first = _imported(client, account_id, data, name)
    rows = _rows(client, str(first["id"]))
    assert _confirm(client, rows[0]) == 200
    status, text = send_file(client, account_id, data, name)
    assert (status, code_of(text)) == (409, "already_imported")
    assert revert(client, str(first["id"]))["status"] == "reverted"
    second = _imported(client, account_id, data, name)
    assert second["id"] != first["id"]
    counts = ("pending", "skipped", "possible_duplicates")
    assert [second[key] for key in counts] == [first[key] for key in counts]
    assert _confirm(client, _rows(client, str(second["id"]))[0]) == 200
    status, text = call(client, "GET", f"/api/v1/imports/{first['id']}")
    assert (status, document(text)["status"]) == (200, "reverted")


def _imported(client: TestClient, account_id: str, data: bytes, name: str) -> dict[str, object]:
    """Upload a file that must be staged.

    Returns:
        The batch counts.
    """
    status, text = send_file(client, account_id, data, name)
    assert status == 201, text
    return document(text)
