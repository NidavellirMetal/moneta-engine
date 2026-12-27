"""Notes, allocation replacement, and bulk label changes on a registered line."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session as DbSession

from moneta.ledger.attest import accept, moved
from moneta.ledger.bodies import AllocationReplace, BulkUpdate
from moneta.ledger.codes import Resolved, category_id, scope_id, subcategory_of, tag_ids
from moneta.ledger.follow import follow, lock_lines
from moneta.ledger.origins import after_edit, origins
from moneta.ledger.outcome import Outcome
from moneta.ledger.parts import prepared, store
from moneta.ledger.view import detail
from moneta.locks import lock_txns
from moneta.models import Allocation, AllocationTag, AuditLog, Txn
from moneta_contracts.enums import AllocationSource


def edit_notes(
    db: DbSession, txn_id: UUID, notes: str | None, user_id: UUID, now: datetime
) -> Outcome:
    """Replace the note and mark the line edited.

    Returns:
        The detail, or a refusal.
    """
    txn = lock_txns(db, [txn_id]).get(txn_id)
    if txn is None:
        return Outcome(404, "not_found", {})
    txn.notes = notes
    txn.updated_at = now
    _record(db, txn.id, user_id, "note", {"fields": ["notes"]})
    return _detail(db, txn.id, 200)


def replace_allocations(
    db: DbSession,
    txn_id: UUID,
    body: AllocationReplace,
    user_id: UUID,
    now: datetime,
) -> Outcome:
    """Replace the parts. The sum check runs before the deferred trigger.

    A conversion fee that has the labels of this line follows it.

    Returns:
        The detail, or a refusal.
    """
    held = lock_lines(db, [txn_id])
    txn = held.lines.get(txn_id)
    if txn is None:
        return Outcome(404, "not_found", {})
    parts = prepared(db, txn.amount_minor, list(body.allocations))
    if isinstance(parts, Outcome):
        return parts
    refused = _attest_parts(db, txn, body, parts)
    if refused is not None:
        return refused
    before = origins(db, [txn.id])
    store(db, txn.id, parts)
    txn.updated_at = now
    _record(db, txn.id, user_id, "allocate", {"count": len(parts)})
    follow(db, held, user_id, now)
    after_edit(db, before, user_id, now)
    return _detail(db, txn.id, 200)


def bulk_update(db: DbSession, body: BulkUpdate, user_id: UUID, now: datetime) -> Outcome:
    """Set labels on every part of each selected line. Amounts stay put, and fees follow.

    Returns:
        The count, or a refusal.
    """
    if len(body.ids) != len(set(body.ids)):
        return Outcome(422, "invalid_body", {})
    held = lock_lines(db, body.ids)
    if set(held.lines) != set(body.ids):
        return Outcome(404, "not_found", {})
    refused = _attest_bulk(db, body, held.lines)
    if refused is not None:
        return refused
    before = origins(db, body.ids)
    for txn_id in body.ids:
        code = _one(db, txn_id, body, user_id, now)
        if code is not None:
            return Outcome(422, code, {})
    follow(db, held, user_id, now)
    after_edit(db, before, user_id, now)
    return Outcome(200, None, {"updated": len(body.ids)})


def _attest_parts(
    db: DbSession, txn: Txn, body: AllocationReplace, parts: list[Resolved]
) -> Outcome | None:
    """Refuse a scope move whose attestation does not match the new parts.

    Returns:
        A refusal, or None when the scopes are unchanged or confirmed.
    """
    if sum(part.amount for part in parts) != txn.amount_minor:
        return None
    current = list(db.scalars(select(Allocation).where(Allocation.txn_id == txn.id)))
    before = [(row.scope_id, row.amount_minor) for row in current]
    after = [(part.scope_id, part.amount) for part in parts]
    if not moved(before, after):
        return None
    if accept(body.attestation, [after], [txn.amount_minor]) is not None:
        return Outcome(409, "attestation_mismatch", {})
    return None


def _attest_bulk(db: DbSession, body: BulkUpdate, txns: dict[UUID, Txn]) -> Outcome | None:
    """Refuse a scope move whose attestation does not match the selection.

    Returns:
        A refusal, or None when the body leaves scopes alone or they match.
    """
    if body.scope_code is None:
        return None
    target = scope_id(db, body.scope_code)
    if target is None:
        return Outcome(422, "scope_required", {})
    before, after, totals = _lines(db, body.ids, txns, target)
    if not any(moved(old, new) for old, new in zip(before, after, strict=True)):
        return None
    if accept(body.attestation, after, totals) is not None:
        return Outcome(409, "attestation_mismatch", {})
    return None


def _lines(
    db: DbSession, ids: list[UUID], txns: dict[UUID, Txn], target: UUID
) -> tuple[list[list[tuple[UUID, int]]], list[list[tuple[UUID, int]]], list[int]]:
    """Pair the current parts with the parts after the scope is applied.

    Returns:
        The current parts, the resulting parts, and each line amount.
    """
    grouped = _grouped(db, ids)
    before: list[list[tuple[UUID, int]]] = []
    after: list[list[tuple[UUID, int]]] = []
    totals: list[int] = []
    for txn_id in ids:
        parts = grouped.get(txn_id, [])
        before.append(parts)
        after.append([(target, part[1]) for part in parts])
        totals.append(txns[txn_id].amount_minor)
    return before, after, totals


def _grouped(db: DbSession, ids: list[UUID]) -> dict[UUID, list[tuple[UUID, int]]]:
    """The current scope and amount of every part on the selected lines.

    Returns:
        Parts keyed by transaction.
    """
    rows = list(db.scalars(select(Allocation).where(Allocation.txn_id.in_(ids))))
    grouped: dict[UUID, list[tuple[UUID, int]]] = {}
    for row in rows:
        grouped.setdefault(row.txn_id, []).append((row.scope_id, row.amount_minor))
    return grouped


def _one(db: DbSession, txn_id: UUID, body: BulkUpdate, user_id: UUID, now: datetime) -> str | None:
    """Update every part of one line.

    Returns:
        A problem code, or None.
    """
    txn = db.get(Txn, txn_id)
    if txn is None:
        return "not_found"
    rows = list(db.scalars(select(Allocation).where(Allocation.txn_id == txn_id)))
    for row in rows:
        code = _row(db, row, body)
        if code is not None:
            return code
    txn.updated_at = now
    _record(db, txn.id, user_id, "bulk", {"fields": _fields(body)})
    return None


def _row(db: DbSession, row: Allocation, body: BulkUpdate) -> str | None:
    """Apply one bulk body to one part. A label that a person chose is `manual`, a tag is not.

    Returns:
        A problem code, or None.
    """
    if (body.scope_code, body.category_code, body.subcategory_code) != (None, None, None):
        row.source = AllocationSource.MANUAL.value
        row.model_version, row.confidence = None, None
    code = _scope(db, row, body.scope_code)
    if code is not None:
        return code
    code = _category(db, row, body)
    if code is not None:
        return code
    return _retag(db, row, body.tags) or _add_tags(db, row, body.add_tags)


def _scope(db: DbSession, row: Allocation, code: str | None) -> str | None:
    """Set the scope when the body names one.

    Returns:
        A problem code, or None.
    """
    if code is None:
        return None
    found = scope_id(db, code)
    if found is None:
        return "scope_required"
    row.scope_id = found
    return None


def _category(db: DbSession, row: Allocation, body: BulkUpdate) -> str | None:
    """Set the category, clearing a subcategory that would not belong.

    Returns:
        A problem code, or None.
    """
    current = row.category_id
    if body.category_code is not None:
        found = category_id(db, body.category_code)
        if found is None:
            return "invalid_body"
        current = found
        row.category_id = found
        row.subcategory_id = None
    return _sub(db, row, current, body.subcategory_code)


def _sub(db: DbSession, row: Allocation, category: UUID, code: str | None) -> str | None:
    """Set the subcategory when it belongs to the category.

    Returns:
        A problem code, or None.
    """
    if code is None:
        return None
    found, refusal = subcategory_of(db, category, code)
    if refusal is not None or found is None:
        return "invalid_body"
    row.subcategory_id = found
    return None


def _retag(db: DbSession, row: Allocation, names: list[str] | None) -> str | None:
    """Replace the tags when the body names them.

    Returns:
        A problem code, or None.
    """
    if names is None:
        return None
    found = tag_ids(db, names)
    if found is None:
        return "invalid_body"
    db.execute(delete(AllocationTag).where(AllocationTag.allocation_id == row.id))
    for tag_id in found:
        db.add(AllocationTag(allocation_id=row.id, tag_id=tag_id))
    return None


def _add_tags(db: DbSession, row: Allocation, names: list[str] | None) -> str | None:
    """Add the named tags to those the part has.

    Returns:
        A problem code, or None.
    """
    if names is None:
        return None
    found = tag_ids(db, names)
    if found is None:
        return "invalid_body"
    held = set(
        db.scalars(select(AllocationTag.tag_id).where(AllocationTag.allocation_id == row.id))
    )
    for tag_id in dict.fromkeys(found):
        if tag_id not in held:
            db.add(AllocationTag(allocation_id=row.id, tag_id=tag_id))
    return None


def _fields(body: BulkUpdate) -> list[str]:
    """The label names that this body changes.

    Returns:
        The field names.
    """
    names: list[str] = []
    if body.scope_code is not None:
        names.append("scope")
    if body.category_code is not None:
        names.append("category")
    if body.subcategory_code is not None:
        names.append("subcategory")
    if body.tags is not None:
        names.append("tags")
    if body.add_tags is not None:
        names.append("add_tags")
    return names


def _detail(db: DbSession, txn_id: UUID, status: int) -> Outcome:
    """The detail document after a successful edit.

    Returns:
        The outcome.
    """
    document = detail(db, txn_id)
    return Outcome(status, None, {} if document is None else document)


def _record(
    db: DbSession, txn_id: UUID, user_id: UUID, action: str, diff: dict[str, object]
) -> None:
    """Record a change. The diff names fields, not the note or the description."""
    db.add(AuditLog(user_id=user_id, entity="txn", entity_id=txn_id, action=action, diff=diff))
