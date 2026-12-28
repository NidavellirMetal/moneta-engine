"""Confirming a card line records its cashback, once. Synthetic rows only."""

from datetime import date
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select

from import_support import _clear
from ledger_support import call
from moneta.models import CashbackEntry, CashbackProgram
from moneta.reports.readout import cetelem_cashback
from pipeline_support import card_account, confirm, rows_of, session
from statement_support import card_file, card_household, forget_statements, uploaded

_BOUGHT = ("06/01/2024", "COMPRA NO PERIODO", "0,30", "10,00", "110,00")
_WITHOUT = ("07/01/2024", "COMPRA SEM RETORNO", "-", "10,00", "120,00")


def test_a_confirmed_line_records_the_cashback_printed_for_it(
    account: tuple[TestClient, str],
) -> None:
    """One entry for the line that printed one, and a revert removes it."""
    with card_household(account) as (client, _checking, card):
        batch = uploaded(client, card, card_file(_BOUGHT, _WITHOUT))
        assert _entries(card) == []
        _confirm_all(client, batch)
        assert _entries(card) == [("statement", date(2024, 1, 6), 1000, 30, True)]
        status, text = call(client, "POST", f"/api/v1/imports/{batch}:revert")
        assert status == 200, text
        assert _entries(card) == []


def test_a_migrated_entry_is_not_recorded_again(account: tuple[TestClient, str]) -> None:
    """The workbook already recorded the cashback of that purchase."""
    with card_household(account) as (client, _checking, card):
        batch = uploaded(client, card, card_file(_BOUGHT))
        _migrated(card, date(2024, 1, 7))
        _confirm_all(client, batch)
        assert [entry[0] for entry in _entries(card)] == ["legacy"]


def test_a_second_card_of_the_issuer_has_its_own_programme(
    account: tuple[TestClient, str],
) -> None:
    """Each card reports its own cashback, and the dashboard adds both."""
    with card_household(account) as (client, _checking, first):
        second = card_account(client)
        try:
            for card in (first, second):
                _confirm_all(client, uploaded(client, card, card_file(_BOUGHT)))
            assert [len(_entries(card)) for card in (first, second)] == [1, 1]
            with session() as db:
                assert cetelem_cashback(db, date(2024, 1, 1), date(2024, 1, 31)) == 60
        finally:
            forget_statements(second)
            _clear(second)


def _confirm_all(client: TestClient, batch_id: str) -> None:
    """Confirm every row of a batch as proposed."""
    for row in rows_of(client, batch_id):
        status, text = confirm(client, row)
        assert status == 200, text


def _entries(account_id: str) -> list[tuple[str, date, int, int, bool]]:
    """Read the cashback of the programme of an account.

    Returns:
        Source, day, purchase, cashback, and whether it names a statement.
    """
    with session() as db:
        stmt = (
            select(CashbackEntry)
            .join(CashbackProgram, CashbackProgram.id == CashbackEntry.program_id)
            .where(CashbackProgram.account_id == account_id)
        )
        return [
            (
                item.source,
                item.entry_date,
                item.base_minor,
                item.cashback_minor,
                item.statement_id is not None,
            )
            for item in db.scalars(stmt)
        ]


def _migrated(account_id: str, day: date) -> None:
    """Record a cashback row as the workbook migration does, without a line."""
    with session() as db:
        own = select(CashbackProgram.id).where(CashbackProgram.account_id == account_id)
        db.add(
            CashbackEntry(
                id=uuid4(),
                program_id=db.scalars(own).one(),
                entry_date=day,
                merchant="DIGITADO A MAO",
                base_minor=1000,
                cashback_minor=30,
                source="legacy",
            )
        )
        db.commit()
