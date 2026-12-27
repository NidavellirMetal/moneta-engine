"""A card file stores its statement, and repeats nothing the migration stored. Synthetic."""

from datetime import UTC, date, datetime
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select

from json_support import document, documents
from ledger_support import call
from moneta.models import AppUser, Statement, Txn
from pipeline_support import confirm, rows_of, session
from statement_support import card_file, card_household, uploaded

_FIRST = ("06/01/2024", "COMPRA NO PERIODO")
_EARLIER = ("28/12/2023", "COMPRA ANTERIOR")
_LATER = ("08/01/2024", "COMPRA DEPOIS")
_PERIOD = (date(2024, 1, 5), date(2024, 2, 4), date(2024, 2, 5), date(2024, 2, 20))
_PRINTED = (_PERIOD, (10000, 12000, 3000), None)


def test_the_statement_is_stored_and_its_lines_name_it(
    account: tuple[TestClient, str],
) -> None:
    """Totals as printed; a confirmed line points at them, and a revert removes both."""
    with card_household(account) as (client, _checking, card):
        batch = uploaded(client, card, _file(_FIRST, _EARLIER))
        (stored,) = _statements(card)
        assert _printed(stored) == _PRINTED
        for row in rows_of(client, batch):
            status, text = confirm(client, row)
            assert status == 200, text
        assert _named(card) == [stored.id, stored.id]
        status, text = call(client, "POST", f"/api/v1/imports/{batch}:revert")
        assert status == 200, text
        assert _statements(card) == []


def test_another_file_of_the_period_adds_no_statement(account: tuple[TestClient, str]) -> None:
    """The same statement downloaded again is one statement."""
    with card_household(account) as (client, _checking, card):
        uploaded(client, card, _file(_FIRST))
        uploaded(client, card, _file(_FIRST, _EARLIER))
        assert len(_statements(card)) == 1


def test_a_migrated_line_is_not_registered_again(account: tuple[TestClient, str]) -> None:
    """One migrated purchase stands for one of two equal lines, a day apart."""
    with card_household(account) as (client, _checking, card):
        _migrated(card, account[1], date(2024, 1, 7), -1000)
        batch = uploaded(client, card, _file(_FIRST, _FIRST))
        assert [row["status"] for row in _all_rows(client, batch)] == ["skipped", "pending"]
        other = uploaded(client, card, _file(_LATER))
        assert [row["status"] for row in _all_rows(client, other)] == ["pending"]


def _file(*bought: tuple[str, str]) -> bytes:
    """Write a statement of purchases of 10,00 each, after an opening debt of 100,00.

    Returns:
        The PDF bytes.
    """
    rows = [
        (day, text, "-", "10,00", f"{110 + 10 * index},00")
        for index, (day, text) in enumerate(bought)
    ]
    return card_file(*rows)


def _printed(found: Statement) -> tuple[object, object, object]:
    """Return the dates, the balances with the debit, and the settlement of a statement."""
    days = (found.period_start, found.period_end, found.statement_date, found.due_date)
    figures = (
        found.previous_balance_minor,
        found.new_balance_minor,
        found.amount_debited_minor,
    )
    return days, figures, found.settlement_txn_id


def _statements(account_id: str) -> list[Statement]:
    """Read the statements of an account.

    Returns:
        The rows.
    """
    with session() as db:
        found = list(db.scalars(select(Statement).where(Statement.account_id == account_id)))
        db.expunge_all()
    return found


def _named(account_id: str) -> list[UUID | None]:
    """Read the statement of each registered line.

    Returns:
        The ids.
    """
    with session() as db:
        stmt = select(Txn.statement_id).where(Txn.account_id == account_id)
        return list(db.scalars(stmt))


def _all_rows(client: TestClient, batch_id: str) -> list[dict[str, object]]:
    """Read every row of a batch, skipped ones included.

    Returns:
        The rows, in file order.
    """
    params: dict[str, object] = {"batch_id": batch_id, "limit": 200}
    status, text = call(client, "GET", "/api/v1/staging/rows", params=params)
    assert status == 200, text
    found = documents(document(text)["items"])
    return sorted(found, key=lambda row: int(str(row["row_no"])))


def _migrated(account_id: str, username: str, day: date, amount: int) -> None:
    """Register a line as the workbook migration does: no batch and no balance."""
    with session() as db:
        user = db.scalars(select(AppUser.id).where(AppUser.username == username)).one()
        db.add(
            Txn(
                account_id=UUID(account_id),
                booking_date=day,
                value_date=day,
                description_raw="DIGITADO A MAO",
                description_norm="DIGITADO A MAO",
                merchant_key="DIGITADO MAO",
                txn_type="purchase",
                amount_minor=amount,
                currency="EUR",
                fingerprint=uuid4().bytes * 2,
                occurrence=1,
                confirmed_by=user,
                confirmed_at=datetime.now(UTC),
                legacy=True,
            )
        )
        db.commit()
