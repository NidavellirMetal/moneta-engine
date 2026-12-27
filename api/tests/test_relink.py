"""Lines confirmed before their other end get their link later. Synthetic rows only."""

from datetime import date
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from json_support import document
from ledger_support import call
from moneta.models import Account, Statement, TxnLink
from pipeline_support import Line, confirm, merchant, session, staged
from refresh_support import refreshed
from relink_support import DEBIT, migrated_debit, settlement_of
from statement_support import card_file, card_household, uploaded

_JOB = "recompute_links"
_BOUGHT = ("06/01/2024", "COMPRA NO PERIODO", "-", "10,00", "110,00")


def test_a_debit_confirmed_before_its_statement_settles_it(
    account: tuple[TestClient, str],
) -> None:
    """The statement arrives after the person confirmed the debit."""
    with card_household(account) as (client, checking, card):
        (row,) = staged(client, checking, [Line(date(2024, 2, 20), DEBIT, -3000)])
        status, text = confirm(client, row, category="cartao_credito")
        assert status == 200, text
        uploaded(client, card, card_file(_BOUGHT))
        refreshed(_JOB)
        assert settlement_of(card) == (_ids(text)[0], True)
        with session() as db:
            assert db.get_one(Account, card).settlement_merchant_key == "CETELEM"


def test_a_migrated_debit_settles_a_new_statement_once(
    account: tuple[TestClient, str],
) -> None:
    """A second run of the job changes nothing."""
    with card_household(account) as (client, checking, card):
        debit = migrated_debit(checking, date(2024, 2, 19), 3000)
        uploaded(client, card, card_file(_BOUGHT))
        refreshed(_JOB)
        assert settlement_of(card) == (debit, True)
        refreshed(_JOB)
        assert settlement_of(card) == (debit, True)


def test_a_line_of_another_category_or_amount_settles_nothing(
    account: tuple[TestClient, str],
) -> None:
    """Without a card name, only an exact card payment counts."""
    with card_household(account) as (client, checking, card):
        migrated_debit(checking, date(2024, 2, 19), 3000, category="casa")
        migrated_debit(checking, date(2024, 2, 19), 2999)
        uploaded(client, card, card_file(_BOUGHT))
        refreshed(_JOB)
        assert settlement_of(card) == (None, False)


def test_a_fee_link_that_a_race_lost_is_written(account: tuple[TestClient, str]) -> None:
    """Removing the row by hand stands for two confirmations that did not see each other."""
    with card_household(account) as (client, checking, _card):
        charged = _confirmed_fee(client, checking)
        with session() as db:
            db.execute(delete(TxnLink).where(TxnLink.from_txn_id == charged))
            db.commit()
        refreshed(_JOB)
        assert len(_links(charged)) == 1


def test_a_link_that_a_person_removed_stays_removed(account: tuple[TestClient, str]) -> None:
    """The person's decision leads."""
    with card_household(account) as (client, checking, _card):
        charged = _confirmed_fee(client, checking)
        (link,) = _links(charged)
        status, text = call(client, "DELETE", f"/api/v1/transactions/{charged}/links/{link}")
        assert status == 204, text
        refreshed(_JOB)
        assert _links(charged) == []


def test_a_settlement_that_exists_is_never_moved(account: tuple[TestClient, str]) -> None:
    """A pointer that is set is left as it is, even when a better debit appears."""
    with card_household(account) as (client, checking, card):
        uploaded(client, card, card_file(_BOUGHT))
        chosen = migrated_debit(checking, date(2024, 2, 24), 100)
        with session() as db:
            found = db.scalars(select(Statement).where(Statement.account_id == card)).one()
            found.settlement_txn_id = UUID(chosen)
            db.commit()
        migrated_debit(checking, date(2024, 2, 19), 3000)
        (row,) = staged(client, checking, [Line(date(2024, 2, 1), f"COMPRA {merchant()}", -5)])
        assert confirm(client, row)[0] == 200
        refreshed(_JOB)
        assert settlement_of(card) == (chosen, False)


def _confirmed_fee(client: TestClient, account_id: str) -> str:
    """Confirm a purchase with its conversion fee.

    Returns:
        The id of the fee.
    """
    lines = [
        Line(date(2024, 3, 30), f"COMPRA {merchant()}", -1000, "11,00USD"),
        Line(date(2024, 3, 30), "TAXA DE CONVERSAO", -10),
    ]
    bought, fee = staged(client, account_id, lines)
    status, text = confirm(client, bought, members=[fee])
    assert status == 200, text
    return _ids(text)[1]


def _ids(text: str) -> list[str]:
    """Read the registered ids of a confirmation.

    Returns:
        Them.
    """
    found = document(text)["txn_ids"]
    assert isinstance(found, list)
    return [str(item) for item in found]


def _links(txn_id: str) -> list[str]:
    """Read the links that start at a line.

    Returns:
        Their ids.
    """
    with session() as db:
        stmt = select(TxnLink.id).where(TxnLink.from_txn_id == txn_id)
        return [str(item) for item in db.scalars(stmt)]
