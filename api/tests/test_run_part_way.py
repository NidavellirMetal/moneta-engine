"""A run that wrote only some of its lines can go on, and can be put back. Synthetic rows only."""

from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from moneta.models import Job, ReclassifyItem, ReclassifyRun
from moneta.runs import perform as performing
from pipeline_support import session
from reclassify_support import accept, rule
from rule_lifecycle_support import _category
from run_support import amounts, applied, cash, line, opened, reverted


@pytest.mark.parametrize("status", ["failed", "applied"])
def test_a_run_that_wrote_lines_can_be_undone_after_a_rule_changed(
    account: tuple[TestClient, str], status: str
) -> None:
    """The refused second acceptance leaves the run as it is, so its lines can go back."""
    with cash(account) as (client, cash_id):
        txn_id = line(client, cash_id, -1000)
        before = amounts(client, txn_id)
        code, _category_id = _category(client)
        run = opened(client, cash_id, rule(client, code, "joint", None))
        run_id = applied(client, run)
        with session() as db:
            chosen = update(ReclassifyRun).where(ReclassifyRun.id == UUID(run_id))
            db.execute(chosen.values(status=status))
            db.commit()
        rule(client, code, "joint", None)

        digest = str(run["result_hash"])
        refused, text = accept(client, run_id, digest, {"accept_label_changes": True})

        assert refused == 409, text
        assert amounts(client, txn_id) != before
        assert reverted(client, run_id) == {"reverted": 1, "skipped_modified": 0}
        assert amounts(client, txn_id) == before


def test_a_line_that_goes_while_a_run_is_written_is_left_out(
    account: tuple[TestClient, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An import can be reverted between two parts. The other lines are still written."""

    def next_part(db: Session, _job: Job, written: int) -> None:
        if not written:
            return
        db.commit()
        with session() as other:
            waiting = select(ReclassifyItem.txn_id).where(ReclassifyItem.applied.is_(False))
            gone = other.scalars(waiting.order_by(ReclassifyItem.txn_id)).first()
            other.execute(delete(ReclassifyItem).where(ReclassifyItem.txn_id == gone))
            other.commit()

    with cash(account) as (client, cash_id):
        lines = [line(client, cash_id, -1000), line(client, cash_id, -2000)]
        code, category_id = _category(client)
        run = opened(client, cash_id, rule(client, code, "joint", None))
        monkeypatch.setattr(performing, "_CHUNK", 1)
        monkeypatch.setattr(performing, "_next_part", next_part)

        run_id = applied(client, run)

        written = [txn_id for txn_id in lines if amounts(client, txn_id)[0][0] == category_id]
        assert len(written) == 1
        with session() as db:
            done = db.get_one(ReclassifyRun, UUID(run_id))
            assert (done.status, done.counts["skipped_modified"]) == ("applied", 1)
