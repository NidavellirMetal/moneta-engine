"""How sure the pending proposals of a batch are, and whether new ones are on the way."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from moneta.models import ImportRow, Job

BANDS = ("high", "medium", "low")
_REFRESH = "reclassify_staging"


def band_counts(db: DbSession, ids: list[UUID]) -> dict[UUID, dict[str, int]]:
    """Count the pending rows of each batch by confidence band.

    Returns:
        The three counts of every batch asked for.
    """
    found = {batch_id: dict.fromkeys(BANDS, 0) for batch_id in ids}
    stmt = (
        select(ImportRow.batch_id, ImportRow.confidence_band, func.count())
        .where(ImportRow.batch_id.in_(ids), ImportRow.status == "pending")
        .group_by(ImportRow.batch_id, ImportRow.confidence_band)
    )
    for batch_id, band, count in db.execute(stmt):
        if band in BANDS:
            found[batch_id][str(band)] = int(count)
    return found


def refreshing(db: DbSession, ids: list[UUID]) -> set[UUID]:
    """Return which batches have a proposal refresh waiting or running.

    Returns:
        Their ids.
    """
    stmt = select(Job.payload).where(Job.kind == _REFRESH, Job.status.in_(("queued", "running")))
    named = {payload.get("batch_id") for payload in db.scalars(stmt)}
    return {batch_id for batch_id in ids if str(batch_id) in named}


def summarised(db: DbSession, rows: list[dict[str, object]]) -> dict[str, object]:
    """Add the bands and the waiting refresh to the pending batches of the inbox summary.

    Returns:
        The batch rows, the counts over all of them, and whether any refresh waits.
    """
    ids = [UUID(str(row["batch_id"])) for row in rows]
    bands, waiting = band_counts(db, ids), refreshing(db, ids)
    for batch_id, row in zip(ids, rows, strict=True):
        row |= {"bands": bands[batch_id], "refresh_pending": batch_id in waiting}
    return {
        "batches": rows,
        "bands": {band: sum(counts[band] for counts in bands.values()) for band in BANDS},
        "refresh_pending": bool(waiting),
    }
