"""A statement with nothing to debit needs no bank line. Synthetic rows only."""

from datetime import UTC, date, datetime

from fastapi.testclient import TestClient
from sqlalchemy import update

from json_support import document, documents
from ledger_support import call
from moneta.jobs.queue import enqueue
from moneta.models import Account, Statement
from moneta.reports.cashmath import card_status
from pipeline_support import session
from refresh_support import refreshed
from relink_support import migrated_debit, settlement_of
from statement_support import card_household, earlier_statement


def test_a_statement_with_nothing_due_is_reconciled_and_takes_no_debit(
    account: tuple[TestClient, str],
) -> None:
    """Even the only debit under the card's name is left alone."""
    with card_household(account) as (client, checking, card):
        statement_id = earlier_statement(card)
        with session() as db:
            db.execute(
                update(Statement)
                .where(Statement.id == statement_id)
                .values(amount_debited_minor=0, purchases_minor=0, due_date=date(2024, 2, 20))
            )
            db.execute(
                update(Account).where(Account.id == card).values(settlement_merchant_key="CETELEM")
            )
            db.commit()
        migrated_debit(checking, date(2024, 2, 19), 500)
        _relink(card)
        refreshed("recompute_links")
        assert settlement_of(card) == (None, False)
        status, text = call(client, "GET", f"/api/v1/statements?account_id={card}")
        assert status == 200, text
        (found,) = documents(document(text)["items"])
        assert (found["status"], found["debit_difference_minor"]) == ("reconciled", None)


def test_the_older_report_agrees() -> None:
    """Nothing due and no line is not a missing debit."""
    assert card_status(0, None) == ("reconciled", 0)


def _relink(account_id: str) -> None:
    """Queue the job. It settles every open statement, whatever batch it names."""
    with session() as db:
        enqueue(db, "recompute_links", {"batch_id": account_id}, datetime.now(UTC))
        db.commit()
