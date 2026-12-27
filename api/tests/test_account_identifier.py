"""A file of one account is not staged or confirmed into another. Synthetic only."""

from fastapi.testclient import TestClient

from json_support import document
from ledger_support import code_of
from pipeline_support import confirm, rows_of
from statement_support import (
    bank_file,
    batch_stats,
    card_file,
    card_household,
    number_of,
    uploaded,
)
from upload_support import send_file

_NUMBER = "0000 111122223333"
_OTHER = "0000 444455556666"
_BOUGHT = ("06/01/2024", "COMPRA NO PERIODO", "-", "10,00", "110,00")


def test_the_first_confirmed_line_names_the_account(account: tuple[TestClient, str]) -> None:
    """After it, a file of another number is refused, also one that was already staged."""
    with card_household(account) as (client, checking, _card):
        first = uploaded(client, checking, bank_file(_NUMBER))
        second = uploaded(client, checking, bank_file(_OTHER, "03-01-2024"))
        assert number_of(checking) == (None, None)
        status, text = confirm(client, rows_of(client, first)[0])
        assert status == 200, text
        assert number_of(checking)[1] == "3333"
        assert _NUMBER.replace(" ", "") not in str(batch_stats(first))
        status, text = confirm(client, rows_of(client, second)[0])
        assert (status, code_of(text)) == (409, "account_mismatch")
        status, text = send_file(client, checking, bank_file(_OTHER, "04-01-2024"), "b.xls")
        assert (status, code_of(text)) == (409, "account_mismatch")


def test_a_known_number_is_refused_elsewhere(account: tuple[TestClient, str]) -> None:
    """The number of one account is not accepted by a second one."""
    with card_household(account) as (client, checking, card):
        batch = uploaded(client, checking, bank_file(_NUMBER))
        status, text = confirm(client, rows_of(client, batch)[0])
        assert status == 200, text
        status, text = send_file(client, card, bank_file(_NUMBER, "03-01-2024"), "b.xls")
        assert (status, code_of(text)) == (409, "account_mismatch")


def test_a_card_statement_needs_a_card_account(account: tuple[TestClient, str]) -> None:
    """A statement prints no number, so the kind of the account decides."""
    with card_household(account) as (client, checking, card):
        status, text = send_file(client, checking, card_file(_BOUGHT), "s.pdf")
        assert (status, code_of(text)) == (409, "account_mismatch")
        status, text = send_file(client, card, card_file(_BOUGHT), "s.pdf")
        assert status == 201, text
        assert document(text)["pending"] == 1
