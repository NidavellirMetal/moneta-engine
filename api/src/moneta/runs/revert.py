"""Restore a preview. A line edited after the apply is left alone."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from moneta.ledger.follow import follow, lock_lines
from moneta.ledger.outcome import Outcome
from moneta.models import ReclassifyItem, ReclassifyRun
from moneta.rules.actor import Actor
from moneta.runs.parts import parts_of, untouched
from moneta.runs.perform import record_change
from moneta.runs.snapshots import snapshots
from moneta.runs.write import put

# A run that failed may have written some of its lines before it stopped.
_WRITTEN = ("applied", "failed")


def revert_run(db: DbSession, actor: Actor, run_id: UUID) -> Outcome:
    """Put back the applied lines that nobody has edited since. Their fees follow.

    Returns:
        How many lines were restored, and how many were left.
    """
    run = db.get(ReclassifyRun, run_id)
    if run is None:
        return Outcome(404, "not_found", {})
    if run.status not in _WRITTEN:
        return Outcome(409, "preview_stale", {})
    restored, skipped = _each(db, run, actor)
    run.status = "reverted"
    run.reverted_at = actor.now
    body: dict[str, object] = {"reverted": restored, "skipped_modified": skipped}
    return Outcome(200, None, body)


def _each(db: DbSession, run: ReclassifyRun, actor: Actor) -> tuple[int, int]:
    """Lock the applied lines, and restore every one that still has the applied parts.

    Returns:
        The restored count and the skipped count.
    """
    written = select(ReclassifyItem).where(
        ReclassifyItem.run_id == run.id, ReclassifyItem.applied.is_(True)
    )
    held = lock_lines(db, [item.txn_id for item in db.scalars(written)])
    items = db.scalars(written.execution_options(populate_existing=True)).all()
    current = snapshots(db, held.lines)
    restored = 0
    for item in items:
        if not untouched(parts_of(item.after), current.get(item.txn_id, [])):
            continue
        put(db, held.lines[item.txn_id], parts_of(item.before), actor.now)
        record_change(db, item.txn_id, actor.user_id, run.id, "reclassify_revert")
        item.applied = False
        restored += 1
    follow(db, held, actor.user_id, actor.now)
    return restored, len(items) - restored
