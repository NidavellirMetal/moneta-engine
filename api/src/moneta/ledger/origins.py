"""Which rule or model proposed the parts of a registered line, across an edit."""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session as DbSession

from moneta.models import Allocation
from moneta.pipeline.labels import coded_parts
from moneta.rules.feedback import OVERRIDE, Event, count, part_label, structure_of


@dataclass(frozen=True)
class Origin:
    """The label of one part and where it came from."""

    label: str
    rule_id: UUID | None
    rule_version: int | None
    model_version: str | None
    confidence: Decimal | None


def origins(db: DbSession, txn_ids: Collection[UUID]) -> dict[UUID, list[Origin]]:
    """Read the labels and origins of some lines before they are edited.

    Returns:
        One entry for each part, in position order, by line.
    """
    return {
        txn_id: [_origin(row, label) for row, label in parts]
        for txn_id, parts in _parts(db, txn_ids).items()
    }


def after_edit(
    db: DbSession, before: dict[UUID, list[Origin]], user_id: UUID, now: datetime
) -> None:
    """Keep the origin of unchanged lines, and count the changed ones against their rules.

    A line whose labels or amounts changed no longer names a rule, so it counts once.

    Args:
        db: The session that edited the lines. It takes no other lock afterwards.
        before: What `origins` returned before the edit.
        user_id: The person.
        now: The time of the edit.
    """
    db.flush()
    events: list[Event] = []
    for txn_id, parts in _parts(db, before).items():
        old = before[txn_id]
        labels = [label for _row, label in parts]
        if sorted(labels) == sorted(item.label for item in old):
            _restore(parts, old)
        else:
            events += _overridden(txn_id, parts, old)
    count(db, events, user_id, now)


def _overridden(
    txn_id: UUID, parts: list[tuple[Allocation, str]], old: list[Origin]
) -> list[Event]:
    """Take the rule off a relabelled line.

    Returns:
        One override for each rule that had labelled it.
    """
    for row, _label in parts:
        row.rule_id, row.rule_version = None, None
    to = structure_of([label for _row, label in parts])
    rules = {item.rule_id for item in old if item.rule_id is not None}
    return [Event(rule_id, txn_id, OVERRIDE, to) for rule_id in rules]


def _parts(db: DbSession, txn_ids: Collection[UUID]) -> dict[UUID, list[tuple[Allocation, str]]]:
    """Read the parts of some lines with their labels.

    Returns:
        The parts of each line, in position order.
    """
    stmt = coded_parts(list(txn_ids)).execution_options(populate_existing=True)
    found: dict[UUID, list[tuple[Allocation, str]]] = {}
    for row, scope, category, sub in db.execute(stmt):
        label = part_label(scope, category, sub, row.amount_minor)
        found.setdefault(row.txn_id, []).append((row, label))
    return found


def _origin(row: Allocation, label: str) -> Origin:
    """Copy the origin of one part.

    Returns:
        It.
    """
    return Origin(label, row.rule_id, row.rule_version, row.model_version, row.confidence)


def _restore(parts: list[tuple[Allocation, str]], old: list[Origin]) -> None:
    """Give each rewritten part the origin of the old part with the same label."""
    left = list(old)
    for row, label in parts:
        match = next(item for item in left if item.label == label)
        left.remove(match)
        row.rule_id, row.rule_version = match.rule_id, match.rule_version
        row.model_version, row.confidence = match.model_version, match.confidence
