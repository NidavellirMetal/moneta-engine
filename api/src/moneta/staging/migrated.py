"""Card lines that the workbook migration already registered. A file does not repeat them."""

from collections.abc import Sequence
from datetime import timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from moneta.models import Account, ImportRow, Txn
from moneta.staging.decide import RowFate
from moneta_contracts.statements import ParsedLine

_DAYS = 3
_WINDOW = timedelta(days=_DAYS)


def already_migrated(
    db: DbSession,
    account: Account,
    lines: Sequence[ParsedLine],
    chosen: Sequence[RowFate],
) -> list[RowFate]:
    """Skip the lines of a card file that a migrated line already stands for.

    A migrated line was typed by hand, so its description and day may differ, and it has no
    balance. It stands for one line of the same amount, at most three days away, once.

    Args:
        db: The session. The caller holds the account lock.
        account: The chosen account.
        lines: The lines of the file.
        chosen: What was decided for each of them.

    Returns:
        The fates, with those lines skipped as duplicates. A person can reopen them.
    """
    if account.kind != "credit_card" or not lines:
        return list(chosen)
    free = _free(db, account.id, lines, chosen)
    found = list(chosen)
    for _gap, index, txn_id in _pairs(lines, chosen, free):
        if found[index].status == "pending" and txn_id in free:
            found[index] = RowFate("skipped", "duplicate", txn_id, None, None)
            del free[txn_id]
    return found


def _free(
    db: DbSession,
    account_id: UUID,
    lines: Sequence[ParsedLine],
    chosen: Sequence[RowFate],
) -> dict[UUID, Txn]:
    """Read the migrated lines near the file that no inbox row has used.

    Returns:
        The lines, by id.
    """
    days = [line.value_date for line in lines]
    used = select(ImportRow.duplicate_of_txn_id).where(ImportRow.duplicate_of_txn_id.is_not(None))
    stmt = select(Txn).where(
        Txn.account_id == account_id,
        Txn.legacy.is_(True),
        Txn.amount_minor.in_({line.amount_minor for line in lines}),
        Txn.value_date.between(min(days) - _WINDOW, max(days) + _WINDOW),
        Txn.id.not_in(used),
    )
    exact = {fate.duplicate_of_txn_id for fate in chosen}
    return {txn.id: txn for txn in db.scalars(stmt) if txn.id not in exact}


def _pairs(
    lines: Sequence[ParsedLine],
    chosen: Sequence[RowFate],
    free: dict[UUID, Txn],
) -> list[tuple[int, int, UUID]]:
    """List every line and migrated line that could be the same, the closest days first.

    Returns:
        The day gap, the position of the line, and the migrated line.
    """
    by_amount: dict[int, list[Txn]] = {}
    for txn in free.values():
        by_amount.setdefault(txn.amount_minor, []).append(txn)
    pairs = (
        (abs((txn.value_date - line.value_date).days), index, txn.id)
        for index, line in enumerate(lines)
        if chosen[index].status == "pending"
        for txn in by_amount.get(line.amount_minor, ())
    )
    return sorted(item for item in pairs if item[0] <= _DAYS)
