"""Write the accepted preview. A second run skips lines already written."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import batched
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from moneta.jobs.lease import hold
from moneta.ledger.follow import follow, lock_lines
from moneta.models import AuditLog, Job, ReclassifyItem, ReclassifyRun
from moneta.reading import uuid_of
from moneta.runs.parts import parts_of, untouched
from moneta.runs.snapshots import snapshots
from moneta.runs.write import put

_KIND = "apply_reclassify_run"
_CHUNK = 500


@dataclass(frozen=True)
class _Change:
    """What every written line records."""

    run_id: UUID
    user_id: UUID
    now: datetime


def perform(db: DbSession, job: Job, now: datetime) -> None:
    """Replace the allocations of the accepted lines.

    A line that a person changed after the preview is left alone and counted. A claimed job
    commits every 500 lines and checks its claim before each part, so a long apply holds its
    locks for a short time. Only the last part sets the run applied.

    Raises:
        ValueError: The payload or the stored parts cannot be applied.
    """
    if job.kind != _KIND:
        raise ValueError(job.kind)
    run_id = uuid_of(job.payload.get("run_id"))
    if run_id is None:
        raise ValueError(job.kind)
    run = db.get(ReclassifyRun, run_id)
    if run is None:
        raise ValueError(job.kind)
    left = _write_selected(db, job, run, now)
    run.counts = {**run.counts, "skipped_modified": left}
    run.status = "applied"
    run.applied_at = now


def _write_selected(db: DbSession, job: Job, run: ReclassifyRun, now: datetime) -> int:
    """Write each selected line that is not already applied, in parts.

    Returns:
        How many lines were left, because a person changed them after the preview.
    """
    selected = _ids(job.payload.get("txn_ids"))
    user_id = _user(job.payload, run)
    stmt = select(ReclassifyItem).where(
        ReclassifyItem.run_id == run.id,
        ReclassifyItem.applied.is_(False),
    )
    found = db.scalars(stmt.order_by(ReclassifyItem.txn_id))
    items = [item for item in found if item.txn_id in selected]
    left = 0
    for index, some in enumerate(batched(items, _CHUNK, strict=False)):
        _next_part(db, job, index)
        left += _write_part(db, some, _Change(run.id, user_id, now))
    return left


def _next_part(db: DbSession, job: Job, written: int) -> None:
    """Commit the finished part of a claimed job, and check the claim for the next one."""
    if job.claim_token is None:
        return
    if written:
        db.commit()
    hold(db, job)


def _write_part(db: DbSession, items: Sequence[ReclassifyItem], change: _Change) -> int:
    """Lock some lines, replace the ones that are still as the preview read them.

    Their conversion fees follow.

    Returns:
        How many lines were left.
    """
    ids = [item.txn_id for item in items]
    held = lock_lines(db, ids)
    current = snapshots(db, ids)
    left = 0
    for item in items:
        if not untouched(parts_of(item.before), current.get(item.txn_id, [])):
            left += 1
            continue
        put(db, held.lines[item.txn_id], parts_of(item.after), change.now)
        record_change(db, item.txn_id, change.user_id, change.run_id, "reclassify")
        item.applied = True
    follow(db, held, change.user_id, change.now)
    return left


def record_change(db: DbSession, txn_id: UUID, user_id: UUID, run_id: UUID, action: str) -> None:
    """Record who applied or reverted a line. The diff names the run."""
    diff: dict[str, object] = {"run_id": str(run_id)}
    db.add(AuditLog(user_id=user_id, entity="txn", entity_id=txn_id, action=action, diff=diff))


def _user(payload: dict[str, object], run: ReclassifyRun) -> UUID:
    """Return the applying user, or the person who opened the preview.

    Returns:
        The user id.
    """
    found = uuid_of(payload.get("user_id"))
    if found is None:
        return run.created_by
    return found


def _ids(raw: object) -> set[UUID]:
    """Read the accepted transaction ids.

    Returns:
        The ids. A missing field selects nothing.
    """
    if not isinstance(raw, str) or not raw:
        return set()
    return {UUID(part) for part in raw.split(",")}
