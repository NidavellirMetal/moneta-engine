"""Copies of registered parts, with all that a revert needs. A copy does not change the line."""

from collections.abc import Collection
from uuid import UUID

from sqlalchemy.orm import Session as DbSession

from moneta.ledger.keep import tags_of
from moneta.models import Allocation
from moneta.pipeline.labels import coded_parts

type Part = dict[str, object]


def snapshots(db: DbSession, txn_ids: Collection[UUID]) -> dict[UUID, list[Part]]:
    """Copy the parts of some registered lines, in two reads.

    Returns:
        One object for each part, in position order, by line.
    """
    stmt = coded_parts(txn_ids).execution_options(populate_existing=True)
    rows = db.execute(stmt).all()
    tags = tags_of(db, [row.id for row, _scope, _category, _sub in rows])
    found: dict[UUID, list[Part]] = {}
    for row, scope, category, sub in rows:
        part = _labels(row, scope, category, sub) | _rest(row, tags.get(row.id, ()))
        found.setdefault(row.txn_id, []).append(part)
    return found


def snapshot(db: DbSession, txn_id: UUID) -> list[Part]:
    """Copy the parts of one registered line.

    Returns:
        One object for each part, in position order.
    """
    return snapshots(db, [txn_id]).get(txn_id, [])


def _labels(row: Allocation, scope: str, category: str, sub: str | None) -> Part:
    """Copy the labels of one part.

    Returns:
        The stored object.
    """
    return {
        "id": str(row.id),
        "amount_minor": row.amount_minor,
        "scope_code": scope,
        "category_code": category,
        "subcategory_code": sub or "",
        "source": row.source,
    }


def _rest(row: Allocation, tags: tuple[UUID, ...]) -> Part:
    """Copy what one part has beside its labels.

    Returns:
        The stored object.
    """
    return {
        "tags": [str(tag) for tag in tags],
        "note": row.note,
        "beneficiary_id": None if row.beneficiary_id is None else str(row.beneficiary_id),
        "confidence": None if row.confidence is None else str(row.confidence),
        "rule_id": None if row.rule_id is None else str(row.rule_id),
        "rule_version": row.rule_version,
        "model_version": row.model_version,
    }
