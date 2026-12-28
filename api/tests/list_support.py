"""Cash lines and staged rows on chosen dates, for the list tests."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from auth_support import database, sign_in
from import_support import _clear
from json_support import document, documents
from ledger_support import call, cash_body, part
from moneta.ledger.query import TxnDates, TxnFlags, TxnIds, TxnQuery, TxnText
from moneta.models import Account, AppUser, ImportBatch, ImportRow, Txn
from staging_flow import _cash


@dataclass(frozen=True)
class Ledger:
    """One account whose lines are written straight to the table."""

    account_id: UUID
    user_id: UUID
    chosen: TxnQuery

    def add(self, day: int) -> UUID:
        """Insert one line, `day` days into May 2024.

        Returns:
            Its id.
        """
        when = date(2024, 5, 1) + timedelta(days=day)
        with database() as db:
            row = Txn(
                account_id=self.account_id,
                booking_date=when,
                value_date=when,
                description_raw="compra",
                description_norm="compra",
                merchant_key="loja",
                txn_type="purchase",
                amount_minor=-100,
                currency="EUR",
                fingerprint=uuid4().bytes,
                occurrence=1,
                confirmed_by=self.user_id,
                confirmed_at=datetime(2024, 6, 1, tzinfo=UTC),
            )
            db.add(row)
            db.flush()
            return row.id


@contextmanager
def ledger() -> Iterator[Ledger]:
    """Make an account and a user for direct inserts, and remove them afterwards.

    Yields:
        The ledger.
    """
    with database() as db:
        name = f"list-{uuid4().hex[:12]}"
        user = AppUser(username=name, display_name="L", password_hash=uuid4().hex)
        account = Account(name="List", kind="cash", institution="Home", currency="EUR")
        db.add_all([user, account])
        db.flush()
        account_id, user_id = account.id, user.id
    chosen = TxnQuery(
        TxnDates(None, None, None, None),
        TxnText(None, None, None, None),
        TxnIds((account_id,), (), (), (), (), None),
        TxnFlags(None, None, None),
    )
    try:
        yield Ledger(account_id, user_id, chosen)
    finally:
        with database() as db:
            db.execute(delete(Txn).where(Txn.account_id == account_id))
            db.execute(delete(Account).where(Account.id == account_id))
            db.execute(delete(AppUser).where(AppUser.id == user_id))


@contextmanager
def cash_account(account: tuple[TestClient, str]) -> Iterator[tuple[TestClient, str]]:
    """Sign in, open a cash account, and remove it with its lines afterwards.

    Yields:
        The client and the account id.
    """
    client, username = account
    sign_in(client, username)
    account_id = _cash(client)
    try:
        yield client, account_id
    finally:
        _clear(account_id)


def entry(client: TestClient, account_id: str, day: str, amount: int = -100) -> str:
    """Register one cash line on a day.

    Returns:
        Its id.
    """
    body = cash_body(account_id, amount)
    body["booking_date"] = body["value_date"] = day
    body["description"] = f"COMPRA {uuid4().hex[:8]}"
    body["allocations"] = [part(amount)]
    status, text = call(client, "POST", "/api/v1/transactions", body)
    assert status == 201, text
    return str(document(text)["id"])


def fetched(
    client: TestClient, path: str, **params: object
) -> tuple[list[dict[str, object]], str | None]:
    """Read one page of a list.

    Returns:
        The items and the next cursor.
    """
    status, text = call(client, "GET", path, params=params)
    assert status == 200, text
    page = document(text)
    cursor = page["next_cursor"]
    return documents(page["items"]), None if cursor is None else str(cursor)


def every_page(client: TestClient, path: str, **params: object) -> list[dict[str, object]]:
    """Follow the cursors to the end.

    Returns:
        Every item, in the order it arrived.
    """
    found, cursor = fetched(client, path, **params)
    while cursor is not None:
        items, cursor = fetched(client, path, cursor=cursor, **params)
        found += items
    return found


def staged(account_id: str, days: list[date | None]) -> list[str]:
    """Store one upload with a pending row for each day. A None day has no value date.

    Returns:
        The row ids, in the order of `days`.
    """
    with database() as db:
        user = db.scalars(select(AppUser.id)).first()
        batch = ImportBatch(
            account_id=UUID(account_id),
            file_sha256=uuid4().bytes,
            file_name="synthetic.csv",
            file_size=1,
            detected_type="bankinter_csv",
            created_by=user,
        )
        db.add(batch)
        db.flush()
        rows = [_row(batch.id, number, day) for number, day in enumerate(days)]
        db.add_all(rows)
        db.flush()
        return [str(row.id) for row in rows]


def _row(batch_id: UUID, number: int, day: date | None) -> ImportRow:
    """One synthetic pending row."""
    return ImportRow(
        batch_id=batch_id,
        row_no=number,
        parsed={"description_norm": "loja sintetica", "amount_minor": -100},
        fingerprint=uuid4().bytes,
        occurrence=1,
        value_date=day,
    )
