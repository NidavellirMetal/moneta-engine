"""Write stored parts to a registered line, for an apply and for its revert."""

from dataclasses import replace
from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from moneta.ledger.codes import Extra, Resolved
from moneta.ledger.outcome import Outcome
from moneta.ledger.parts import prepared, store
from moneta.models import Allocation, Txn
from moneta.reading import uuid_of
from moneta.runs.parts import draft_of, kept_in, text_of
from moneta.runs.snapshots import Part


def put(db: DbSession, txn: Txn, parts: list[Part], now: datetime) -> None:
    """Replace the parts of a locked line, with their tags, notes, and origin.

    Raises:
        ValueError: The stored parts no longer resolve.
    """
    ready = prepared(db, txn.amount_minor, [draft_of(part) for part in parts])
    if isinstance(ready, Outcome):
        raise ValueError(ready.code)
    store(db, txn.id, [_full(item, part) for item, part in zip(ready, parts, strict=True)])
    stmt = select(Allocation).where(Allocation.txn_id == txn.id).order_by(Allocation.position)
    for row, part in zip(db.scalars(stmt), parts, strict=True):
        _origin(row, part)
    txn.updated_at = now


def _full(item: Resolved, part: Part) -> Resolved:
    """Add the stored tags, note, and beneficiary.

    Returns:
        The part to write.
    """
    kept = kept_in(part)
    return replace(item, tags=kept.tags, extra=Extra(kept.note, kept.beneficiary_id))


def _origin(row: Allocation, part: Part) -> None:
    """Set which rule or model proposed a part, and how sure it was."""
    version = part.get("rule_version")
    row.rule_id = uuid_of(part.get("rule_id"))
    row.rule_version = version if isinstance(version, int) else None
    row.model_version = text_of(part, "model_version") or None
    confidence = text_of(part, "confidence")
    row.confidence = Decimal(confidence) if confidence else None
