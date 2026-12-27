"""A page of statements costs the same number of queries whatever its length."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.engine import Engine

from json_support import document, documents
from ledger_support import call
from pipeline_support import confirm, rows_of
from relink_support import migrated_debit
from statement_support import card_file, card_household, earlier_statement, uploaded

_BOUGHT = ("06/01/2024", "COMPRA NO PERIODO", "-", "10,00", "110,00")
_MORE = ("07/01/2024", "COMPRA LOJA TESTE", "-", "5,00", "115,00")


def test_a_page_of_five_statements_reads_as_much_as_one_of_one(
    account: tuple[TestClient, str],
) -> None:
    """Each statement has lines, a waiting row, or a debit."""
    with card_household(account) as (client, checking, card):
        batch = uploaded(client, card, card_file(_BOUGHT, _MORE))
        (first, _waiting) = rows_of(client, batch)
        assert confirm(client, first)[0] == 200
        _pay(client, checking, _ids(client, card)[0], day=19)
        one = _cost(client, card, expected=1)
        for back in range(1, 5):
            _pay(client, checking, earlier_statement(card, months_back=back), day=19 - back)
        assert _cost(client, card, expected=5) == one


def _pay(client: TestClient, account_id: str, statement_id: str, *, day: int) -> None:
    """Give a statement a debit of its own."""
    debit = migrated_debit(account_id, date(2024, 2, day), 3000)
    path = f"/api/v1/statements/{statement_id}/settlement"
    assert call(client, "PUT", path, {"txn_id": debit})[0] == 200


def _ids(client: TestClient, card_id: str) -> list[str]:
    """Read the ids of the card's statements.

    Returns:
        Them.
    """
    status, text = call(client, "GET", f"/api/v1/statements?account_id={card_id}")
    assert status == 200, text
    return [str(item["id"]) for item in documents(document(text)["items"])]


def _cost(client: TestClient, card_id: str, *, expected: int) -> int:
    """Count the statements sent to the database for one page.

    Returns:
        The count.
    """
    with _counted() as sent:
        found = _ids(client, card_id)
    assert len(found) == expected
    return len(sent)


@contextmanager
def _counted() -> Iterator[list[str]]:
    """Collect the SQL sent while the block runs.

    Yields:
        The statements.
    """
    sent: list[str] = []

    def note(_conn: object, _cursor: object, statement: str, *_rest: object) -> None:
        sent.append(statement)

    event.listen(Engine, "before_cursor_execute", note)
    try:
        yield sent
    finally:
        event.remove(Engine, "before_cursor_execute", note)
