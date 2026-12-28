"""Inbox rows that the worker does not propose again follow a subcategory or tag that is renamed."""

from collections.abc import Callable, Sequence

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session as DbSession

from moneta.locks import lock_batches
from moneta.models import ImportRow
from moneta.pipeline.document import proposal_digest
from moneta.rules.row_labels import PROPOSED, changed, labels_of

type _Part = dict[str, object]


def lock_kept(db: DbSession) -> Sequence[ImportRow]:
    """Lock and read the rows that keep their proposal: edited ones, and skipped ones.

    The batches come before the ruleset in the lock order, so call this before the ruleset is
    locked.

    Returns:
        The rows, as they are under the lock.
    """
    kept = or_(and_(ImportRow.status == "pending", ImportRow.edited), ImportRow.status == "skipped")
    lock_batches(db, set(db.scalars(select(ImportRow.batch_id).where(kept).distinct())))
    stmt = select(ImportRow).where(kept).order_by(ImportRow.id)
    return db.scalars(stmt.execution_options(populate_existing=True)).all()


def follow_name(db: DbSession, change: Callable[[_Part], _Part]) -> None:
    """Rewrite the parts of the kept rows, with their hash.

    Args:
        db: The session of the change. The caller commits.
        change: Returns the part with the new name, or the part itself.
    """
    for row in lock_kept(db):
        parts = (row.proposal or {}).get("allocations")
        if not isinstance(parts, list):
            continue
        renamed = [change(part) for part in parts if isinstance(part, dict)]
        if renamed != parts:
            _store(row, renamed)


def _store(row: ImportRow, parts: list[_Part]) -> None:
    """Replace the parts. A row whose labels a person kept still counts as kept."""
    as_proposed = not changed(row)
    digest = proposal_digest(parts)
    row.proposal = {**(row.proposal or {}), "allocations": parts, "hash": digest.hex()}
    row.proposal_hash = digest
    why = row.explanation or {}
    if as_proposed and PROPOSED in why:
        row.explanation = {**why, PROPOSED: labels_of(row)}
