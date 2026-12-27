"""The labels that people chose instead of a proposal, for the suggest job."""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from moneta.models import Account, ImportRow, Txn
from moneta.rules.facts import txn_line
from moneta.rules.feedback import structure_of
from moneta.rules.row_labels import changed, labels_of
from moneta_classify.rule_facts import ObservedLine


def corrections(db: DbSession, since: datetime) -> list[ObservedLine]:
    """Read the registered lines whose proposal a person changed before confirming.

    Args:
        db: The session.
        since: The earliest confirmation that counts.

    Returns:
        Each line with the shape the person chose, earliest first.
    """
    stmt = (
        select(ImportRow, Txn, Account.kind)
        .join(Txn, Txn.id == ImportRow.txn_id)
        .join(Account, Account.id == Txn.account_id)
        .where(ImportRow.status == "confirmed", ImportRow.edited, ImportRow.decided_at >= since)
        .order_by(ImportRow.decided_at, ImportRow.id)
    )
    return [
        ObservedLine(txn_line(txn, str(kind)), structure_of(labels_of(row)))
        for row, txn, kind in db.execute(stmt)
        if changed(row)
    ]
