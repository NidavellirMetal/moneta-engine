"""The bank debit of a card finds its statement, and a person confirms it. Synthetic only."""

from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy import select

from json_support import nested
from moneta.models import Account, Statement
from pipeline_support import Line, confirm, parts, proposal, rows_of, session, staged
from refresh_support import refreshed
from statement_support import card_file, card_household, uploaded

_DEBIT = "DD CETELEM-000123456"
_BOUGHT = ("06/01/2024", "COMPRA NO PERIODO", "-", "10,00", "110,00")


def test_the_first_settlement_names_the_debit_of_the_card(
    account: tuple[TestClient, str],
) -> None:
    """Amount and due date find it once; after confirmation the name does."""
    with card_household(account) as (client, checking, card):
        uploaded(client, card, card_file(_BOUGHT))
        (row,) = staged(client, checking, [_debit(20, 3000)])
        assert _proposed(row) == ("card_settlement", "cartao_credito")
        status, text = confirm(client, row)
        assert status == 200, text
        assert _settled(card) == (True, True, "CETELEM")
        (later,) = staged(client, checking, [_debit(21, 4100)])
        assert parts(later)[0]["category_code"] == "cartao_credito"


def test_a_debit_that_waited_is_linked_when_the_statement_arrives(
    account: tuple[TestClient, str],
) -> None:
    """Uploading the statement refreshes the open inbox."""
    with card_household(account) as (client, checking, card):
        (row,) = staged(client, checking, [_debit(19, 3000)])
        assert "link" not in proposal(row)
        uploaded(client, card, card_file(_BOUGHT))
        refreshed()
        (found,) = rows_of(client, str(row["batch_id"]))
        assert _proposed(found) == ("card_settlement", "cartao_credito")


def test_a_debit_given_another_category_settles_nothing(
    account: tuple[TestClient, str],
) -> None:
    """The person's decision leads."""
    with card_household(account) as (client, checking, card):
        uploaded(client, card, card_file(_BOUGHT))
        (row,) = staged(client, checking, [_debit(20, 3000)])
        status, text = confirm(client, row, category="casa")
        assert status == 200, text
        assert _settled(card) == (False, False, None)


def test_an_unknown_debit_of_another_amount_is_left_alone(
    account: tuple[TestClient, str],
) -> None:
    """Without the name, only the exact amount of a statement says whose it is."""
    with card_household(account) as (client, checking, card):
        uploaded(client, card, card_file(_BOUGHT))
        (row,) = staged(client, checking, [_debit(20, 2999)])
        assert "link" not in proposal(row)


def _debit(day: int, cents: int) -> Line:
    """A direct debit of the card in February.

    Returns:
        The bank line.
    """
    return Line(date(2024, 2, day), _DEBIT, -cents)


def _proposed(row: dict[str, object]) -> tuple[object, object]:
    """Return the link type and the category of a proposal."""
    return nested(proposal(row)["link"])["type"], parts(row)[0]["category_code"]


def _settled(card_id: str) -> tuple[bool, bool, str | None]:
    """Read the settlement of the card's statement.

    Returns:
        Whether a debit is named, whether it matches, and the debit name of the card.
    """
    with session() as db:
        found = db.scalars(select(Statement).where(Statement.account_id == card_id)).one()
        name = db.get_one(Account, card_id).settlement_merchant_key
        return found.settlement_txn_id is not None, found.reconciled, name
