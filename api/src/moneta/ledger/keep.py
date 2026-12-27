"""What a person added to the parts of a line. It stays when only the labels are replaced."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from moneta.ledger.codes import Extra, Resolved
from moneta.models import Allocation, AllocationTag

_NOTE = 200


@dataclass(frozen=True)
class Kept:
    """The tags, the note, and the beneficiary of one part."""

    tags: tuple[UUID, ...] = ()
    note: str | None = None
    beneficiary_id: UUID | None = None


def kept_of(db: DbSession, txn_ids: Collection[UUID]) -> dict[UUID, list[Kept]]:
    """Read what the parts of some lines carry beside their labels.

    Returns:
        One entry for each part, in position order, by line.
    """
    stmt = (
        select(Allocation)
        .where(Allocation.txn_id.in_(txn_ids))
        .order_by(Allocation.txn_id, Allocation.position)
    )
    rows = db.scalars(stmt).all()
    tags = tags_of(db, [row.id for row in rows])
    found: dict[UUID, list[Kept]] = {}
    for row in rows:
        kept = Kept(tags.get(row.id, ()), row.note, row.beneficiary_id)
        found.setdefault(row.txn_id, []).append(kept)
    return found


def tags_of(db: DbSession, part_ids: Collection[UUID]) -> dict[UUID, tuple[UUID, ...]]:
    """Read the tags of some parts.

    Returns:
        The tag ids of each part that has any, in a fixed order.
    """
    stmt = (
        select(AllocationTag.allocation_id, AllocationTag.tag_id)
        .where(AllocationTag.allocation_id.in_(part_ids))
        .order_by(AllocationTag.allocation_id, AllocationTag.tag_id)
    )
    found: dict[UUID, tuple[UUID, ...]] = {}
    for part_id, tag_id in db.execute(stmt):
        found[part_id] = (*found.get(part_id, ()), tag_id)
    return found


def spread(held: Sequence[Kept], count: int) -> list[Kept]:
    """Match what the old parts carry to the new parts.

    With as many parts as before, each part keeps its own. Otherwise every new part gets all the
    tags, and the beneficiary when there was only one. The notes go to the first part, joined.

    Returns:
        One entry for each new part.
    """
    if len(held) == count:
        return list(held)
    tags = tuple(dict.fromkeys(tag for item in held for tag in item.tags))
    people = {item.beneficiary_id for item in held}
    shared = Kept(tags, None, people.pop() if len(people) == 1 else None)
    return [replace(shared, note=_joined(held)), *[shared] * (count - 1)]


def _joined(held: Sequence[Kept]) -> str | None:
    """Join the notes of some parts, up to the length that a note may have.

    Returns:
        The text, or None when there is no note.
    """
    return " / ".join(item.note for item in held if item.note)[:_NOTE] or None


def keep(parts: Sequence[Resolved], held: Sequence[Kept]) -> list[Resolved]:
    """Add what the old parts carry to the new ones. What a new part names itself wins.

    Returns:
        The parts.
    """
    matched = spread(held, len(parts))
    return [_with(part, item) for part, item in zip(parts, matched, strict=True)]


def _with(part: Resolved, item: Kept) -> Resolved:
    """Add one entry to one part.

    Returns:
        The part.
    """
    extra = Extra(part.extra.note or item.note, part.extra.beneficiary_id or item.beneficiary_id)
    return replace(part, tags=tuple(dict.fromkeys((*part.tags, *item.tags))), extra=extra)
