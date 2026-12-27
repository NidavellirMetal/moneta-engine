"""Read import batches. A read does not register a line."""

from datetime import date, datetime
from uuid import UUID

from sqlalchemy import select, tuple_
from sqlalchemy.orm import Session as DbSession

from moneta.cursors import Mark
from moneta.models import Account, ImportBatch, ImportRow
from moneta.staging.progress import band_counts, refreshing

_SHOWN = 50


def list_batches(
    db: DbSession,
    account_id: UUID | None,
    after: Mark | None,
    limit: int,
) -> tuple[list[dict[str, object]], Mark | None]:
    """Return one page of uploads, newest first.

    Returns:
        The page, and the place the next page starts after.
    """
    rows = _page(db, account_id, after, limit + 1)
    page = rows[:limit]
    nxt = None if len(rows) <= limit else Mark(None, page[-1].id, page[-1].created_at)
    return _documents(db, page), nxt


def batch_detail(db: DbSession, batch_id: UUID) -> dict[str, object] | None:
    """Return one upload.

    Returns:
        The document, or None when the batch is missing.
    """
    row = db.get(ImportBatch, batch_id)
    if row is None:
        return None
    return _documents(db, [row])[0]


def _page(
    db: DbSession,
    account_id: UUID | None,
    after: Mark | None,
    limit: int,
) -> list[ImportBatch]:
    """Load one page plus the lookahead row.

    Returns:
        The rows, newest first.
    """
    stmt = select(ImportBatch).order_by(ImportBatch.created_at.desc(), ImportBatch.id.desc())
    if account_id is not None:
        stmt = stmt.where(ImportBatch.account_id == account_id)
    if after is not None:
        place = tuple_(ImportBatch.created_at, ImportBatch.id)
        stmt = stmt.where(place < tuple_(after.at, after.id))
    return list(db.scalars(stmt.limit(limit)))


def _documents(db: DbSession, rows: list[ImportBatch]) -> list[dict[str, object]]:
    """Attach live counts, the account name, and whether a refresh waits.

    Returns:
        The public documents.
    """
    ids = [row.id for row in rows]
    totals = _totals(db, ids)
    names = _names(db, [row.account_id for row in rows])
    bands = band_counts(db, ids)
    waiting = refreshing(db, ids)
    return [
        _item(row, names.get(row.account_id, ""), totals.get(row.id, {}))
        | {"bands": bands[row.id], "refresh_pending": row.id in waiting}
        for row in rows
    ]


def _totals(db: DbSession, ids: list[UUID]) -> dict[UUID, dict[str, int]]:
    """Count inbox rows by status.

    Returns:
        Pending, confirmed, and skipped counts.
    """
    found: dict[UUID, dict[str, int]] = {item: {} for item in ids}
    if not ids:
        return found
    stmt = select(ImportRow.batch_id, ImportRow.status).where(ImportRow.batch_id.in_(ids))
    for batch_id, status in db.execute(stmt):
        bucket = found[batch_id]
        key = str(status)
        bucket[key] = bucket.get(key, 0) + 1
    return found


def _names(db: DbSession, ids: list[UUID]) -> dict[UUID, str]:
    """Read the account names for a page.

    Returns:
        The name of each account.
    """
    found: dict[UUID, str] = {}
    if not ids:
        return found
    stmt = select(Account.id, Account.name).where(Account.id.in_(ids))
    for account_id, name in db.execute(stmt):
        found[account_id] = name
    return found


def _item(row: ImportBatch, account_name: str, counts: dict[str, int]) -> dict[str, object]:
    """One history row.

    Returns:
        The document. Pending rows stay out of the ledger.
    """
    pending = counts.get("pending", 0)
    confirmed = counts.get("confirmed", 0)
    skipped = counts.get("skipped", 0)
    return {
        "id": str(row.id),
        "account_id": str(row.account_id),
        "account_name": account_name,
        "file_name": row.file_name,
        "status": row.status,
        "created_at": _when(row.created_at),
        "period_start": _day(row.period_start),
        "period_end": _day(row.period_end),
        "pending": pending,
        "confirmed": confirmed,
        "skipped": skipped,
        "lines": pending + confirmed + skipped,
        "possible_duplicates": _possible(row.stats),
        "balance": _balance(row.stats),
    }


def _possible(stats: dict[str, object]) -> int:
    """Read the stored close-match count.

    Returns:
        Zero when the stored value is not a count.
    """
    value = stats.get("possible_duplicates", 0)
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return value


def _balance(stats: dict[str, object]) -> dict[str, object] | None:
    """Read the stored balance check.

    Returns:
        The count and the first rows that break it, or None when nothing was checked.
    """
    rows = stats.get("balance_mismatch")
    if not isinstance(rows, list):
        return None
    return {"mismatch_count": len(rows), "mismatch_rows": rows[:_SHOWN]}


def _when(value: datetime) -> str:
    """Format a timestamp.

    Returns:
        The ISO 8601 text.
    """
    return value.isoformat()


def _day(value: date | None) -> str | None:
    """Format a period bound.

    Returns:
        The ISO date, or None.
    """
    if value is None:
        return None
    return value.isoformat()
