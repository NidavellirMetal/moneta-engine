"""Count what people did with the proposals of a rule.

A hit is a confirmation that kept what the rule proposed. An override is a change of the labels
or amounts, before the confirmation or later. Each count is also written to the audit log, so
that a reverted import can take it back and a diagnostic can list what people chose instead.
"""

from collections import Counter
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import Text, cast, exists, func, select, update
from sqlalchemy.orm import Session as DbSession

from moneta.models import AuditLog, RuleStat, Txn

HIT = "hit"
OVERRIDE = "override"
_ENTITY = "rule"
_NAMED = 3


@dataclass(frozen=True)
class Event:
    """What one line says about one rule. `to` is what the line has now."""

    rule_id: UUID
    txn_id: UUID
    action: str
    to: str


def part_label(scope: object, category: object, sub: object, amount: object) -> str:
    """Name what one part says. Tags and notes are not part of it.

    Returns:
        Scope, category, subcategory, and amount.
    """
    return f"{scope or ''}/{category}/{sub or ''}/{amount}"


def structure_of(labels: Sequence[str]) -> str:
    """Drop the amounts, which differ from line to line.

    Returns:
        The labels of the parts in order, as the suggestions and diagnostics name them.
    """
    return "|".join(label.rsplit("/", 1)[0] for label in labels)


def count(db: DbSession, events: Sequence[Event], user_id: UUID, now: datetime) -> None:
    """Add the events to the counters, one update for each rule, in rule order.

    Args:
        db: The session. It may hold row and job locks, and takes no other lock afterwards.
        events: One event for each line and rule.
        user_id: The person.
        now: The time of the decision.
    """
    hits = Counter(item.rule_id for item in events if item.action == HIT)
    changed = Counter(item.rule_id for item in events if item.action == OVERRIDE)
    for rule_id in sorted(set(hits) | set(changed)):
        _add(db, rule_id, hits[rule_id], changed[rule_id])
        _stamp(db, rule_id, hits[rule_id], changed[rule_id], now)
    db.add_all(
        AuditLog(
            user_id=user_id,
            entity=_ENTITY,
            entity_id=item.rule_id,
            action=item.action,
            diff={"txn_id": str(item.txn_id), "to": item.to},
        )
        for item in events
    )


def withdraw(db: DbSession, txn_ids: Collection[UUID]) -> None:
    """Take back what these lines added, because they are being removed.

    Args:
        db: The session. It takes no other lock afterwards.
        txn_ids: The lines.
    """
    named = func.jsonb_extract_path_text(AuditLog.diff, "txn_id", type_=Text)
    stmt = (
        select(AuditLog.entity_id, AuditLog.action, func.count())
        .where(AuditLog.entity == _ENTITY, AuditLog.action.in_((HIT, OVERRIDE)))
        .where(named.in_([str(item) for item in txn_ids]))
        .group_by(AuditLog.entity_id, AuditLog.action)
    )
    found: dict[tuple[UUID, str], int] = {
        (rule_id, action): total for rule_id, action, total in db.execute(stmt)
    }
    for rule_id in sorted({rule_id for rule_id, _action in found}):
        hits, changed = found.get((rule_id, HIT), 0), found.get((rule_id, OVERRIDE), 0)
        _add(db, rule_id, -hits, -changed)


def common_corrections(db: DbSession) -> dict[str, tuple[str, ...]]:
    """Read what people most often chose instead of each rule's proposal.

    A correction of a line that was removed since does not count.

    Returns:
        At most three label sets for each rule id, most common first.
    """
    to = func.jsonb_extract_path_text(AuditLog.diff, "to", type_=Text)
    line = func.jsonb_extract_path_text(AuditLog.diff, "txn_id", type_=Text)
    stmt = (
        select(AuditLog.entity_id, to)
        .where(AuditLog.entity == _ENTITY, AuditLog.action == OVERRIDE)
        .where(exists().where(cast(Txn.id, Text) == line))
        .group_by(AuditLog.entity_id, to)
        .order_by(AuditLog.entity_id, func.count().desc(), to)
    )
    found: dict[str, tuple[str, ...]] = {}
    for rule_id, chosen in db.execute(stmt):
        held = found.get(str(rule_id), ())
        found[str(rule_id)] = (*held, str(chosen))[:_NAMED]
    return found


def lock_stats(db: DbSession) -> None:
    """Lock every counter in rule order, for an update of all of them."""
    stmt = select(RuleStat.rule_id).order_by(RuleStat.rule_id).with_for_update(key_share=True)
    db.execute(stmt).all()


def _add(db: DbSession, rule_id: UUID, hits: int, changed: int) -> None:
    """Move the two counters of one rule."""
    db.execute(
        update(RuleStat)
        .where(RuleStat.rule_id == rule_id)
        .values(
            hits_total=RuleStat.hits_total + hits,
            overridden_total=RuleStat.overridden_total + changed,
        )
    )


def _stamp(db: DbSession, rule_id: UUID, hits: int, changed: int, now: datetime) -> None:
    """Keep when a rule was last kept and last changed."""
    stmt = update(RuleStat).where(RuleStat.rule_id == rule_id)
    if hits:
        db.execute(stmt.values(last_hit_at=now))
    if changed:
        db.execute(stmt.values(last_overridden_at=now))
