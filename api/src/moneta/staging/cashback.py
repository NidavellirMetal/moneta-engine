"""Record the cashback that a card statement printed for a line a person confirmed."""

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from moneta.models import CashbackEntry, CashbackProgram, ImportBatch, ImportRow, Txn
from moneta.staging.statements import programme_of

# The workbook holds the day a person typed, which may differ from the printed one.
_WINDOW = timedelta(days=3)


def record_cashback(db: DbSession, row: ImportRow, txn: Txn) -> None:
    """Add the cashback entry of a registered card line, unless the migration already did.

    Args:
        db: The session that registered the line.
        row: The inbox row of the line.
        txn: The registered line.
    """
    back = row.parsed.get("cashback_minor")
    if not isinstance(back, int) or back == 0:
        return
    code = programme_of(db.get_one(ImportBatch, row.batch_id))
    if code is None:
        return
    stmt = select(CashbackProgram.id).where(CashbackProgram.code == code)
    programme = db.scalars(stmt).one()
    entry = CashbackEntry(
        program_id=programme,
        txn_id=txn.id,
        statement_id=txn.statement_id,
        entry_date=txn.value_date,
        merchant=txn.merchant_key,
        base_minor=-txn.amount_minor,
        cashback_minor=back,
        source="statement",
    )
    if not _migrated(db, txn, entry):
        db.add(entry)


def _migrated(db: DbSession, txn: Txn, entry: CashbackEntry) -> bool:
    """Return whether a migrated entry already stands for this line.

    Equal purchases of a few days are counted: each migrated entry covers one of them.

    Returns:
        True when there are no more such lines than migrated entries.
    """
    first, last = txn.value_date - _WINDOW, txn.value_date + _WINDOW
    stored = select(func.count()).where(
        CashbackEntry.program_id == entry.program_id,
        CashbackEntry.source == "legacy",
        CashbackEntry.base_minor == entry.base_minor,
        CashbackEntry.cashback_minor == entry.cashback_minor,
        CashbackEntry.entry_date.between(first, last),
    )
    migrated = db.scalar(stored) or 0
    lines = select(func.count()).where(
        Txn.account_id == txn.account_id,
        Txn.amount_minor == txn.amount_minor,
        Txn.value_date.between(first, last),
    )
    return migrated > 0 and (db.scalar(lines) or 0) <= migrated
