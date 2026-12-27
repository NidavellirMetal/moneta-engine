"""Card accounts, card statements, and bank workbooks for tests. Synthetic data only."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy import delete, select, update

from auth_support import sign_in
from import_support import _clear, _household
from json_support import document
from moneta.models import Account, CashbackEntry, CashbackProgram, ImportBatch, Statement, Txn
from moneta_ingest.synthetic_books import _workbook
from moneta_ingest.synthetic_pdf import movement, statement_of
from pipeline_support import card_account, session
from upload_support import send_file


@contextmanager
def card_household(account: tuple[TestClient, str]) -> Iterator[tuple[TestClient, str, str]]:
    """Sign in with a checking account and a card account, and remove both afterwards.

    Yields:
        The client, the checking account id, and the card account id.
    """
    client, username = account
    sign_in(client, username)
    with _household(account) as (_client, _name, checking):
        card = card_account(client)
        try:
            yield client, checking, card
        finally:
            forget_statements(card)
            forget_statements(checking)
            _clear(card)


def forget_statements(account_id: str) -> None:
    """Remove the statements, cashback, and programmes of an account."""
    with session() as db:
        own = select(Statement.id).where(Statement.account_id == account_id)
        lines = select(Txn.id).where(Txn.account_id == account_id)
        db.execute(delete(CashbackEntry).where(CashbackEntry.statement_id.in_(own)))
        db.execute(delete(CashbackEntry).where(CashbackEntry.txn_id.in_(lines)))
        db.execute(update(Txn).where(Txn.statement_id.in_(own)).values(statement_id=None))
        db.execute(delete(Statement).where(Statement.account_id == account_id))
        programmes = select(CashbackProgram.id).where(CashbackProgram.account_id == account_id)
        db.execute(delete(CashbackEntry).where(CashbackEntry.program_id.in_(programmes)))
        db.execute(delete(CashbackProgram).where(CashbackProgram.account_id == account_id))
        db.commit()


def earlier_statement(account_id: str, months_back: int = 1) -> str:
    """Store a statement of a month before. The synthetic file always prints the same month.

    Returns:
        Its id.
    """
    with session() as db:
        found = Statement(
            account_id=account_id,
            period_start=date(2023, 13 - months_back, 5),
            period_end=date(2023, 13 - months_back, 28),
            statement_date=date(2024, 1, 6 - months_back),
            previous_balance_minor=0,
            purchases_minor=-100,
            payments_minor=0,
            new_balance_minor=100,
            amount_debited_minor=100,
        )
        db.add(found)
        db.commit()
        return str(found.id)


def card_file(*rows: tuple[str, str, str, str, str]) -> bytes:
    """Write a statement of these movements: day, text, cashback, amount, and balance.

    Returns:
        The PDF bytes.
    """
    moved = [movement(day, text, (back, amount, after)) for day, text, back, amount, after in rows]
    cashback = sum(_cents(row[2]) for row in rows if row[2] != "-")
    printed = "-" if cashback == 0 else f"{cashback // 100},{cashback % 100:02}"
    return statement_of(moved, rows[-1][4], printed)


def bank_file(number: str, day: str = "02-01-2024") -> bytes:
    """Write a bank workbook with one purchase that names its account.

    Returns:
        The workbook bytes.
    """
    row: list[object] = [day, day, "COMPRA LOJA TESTE", "-", "-10,50", "EUR", "", "-", "-"]
    return _workbook([row], number=number)


def uploaded(client: TestClient, account_id: str, data: bytes) -> str:
    """Upload a file that must be accepted.

    Returns:
        The batch id.
    """
    status, text = send_file(client, account_id, data, "statement.bin")
    assert status == 201, text
    return str(document(text)["id"])


def number_of(account_id: str) -> tuple[bytes | None, str | None]:
    """Read what is stored of an account's number.

    Returns:
        The hash and the last four characters.
    """
    with session() as db:
        found = db.get_one(Account, account_id)
        return found.identifier_hmac, found.identifier_last4


def batch_stats(batch_id: str) -> dict[str, object]:
    """Read the stored notes of a batch.

    Returns:
        The document.
    """
    with session() as db:
        return dict(db.get_one(ImportBatch, batch_id).stats)


def _cents(text: str) -> int:
    """Read a synthetic amount such as `1,23`.

    Returns:
        The cents.
    """
    return int(text.replace(".", "").replace(",", ""))
