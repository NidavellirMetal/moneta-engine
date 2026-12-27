"""What a person's decision on an inbox row says about its proposal."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session as DbSession

from moneta.jobs.suggest import queue_suggest
from moneta.models import ImportRow
from moneta.reading import uuid_of
from moneta.rules.feedback import HIT, OVERRIDE, Event, count, part_label, structure_of

_PROPOSED = "proposed"


def remember(row: ImportRow) -> None:
    """Keep the labels a row was proposed with, before a person first edits it."""
    why = dict(row.explanation or {})
    why.setdefault(_PROPOSED, _labels(row))
    row.explanation = why


def changed(row: ImportRow) -> bool:
    """Return whether a person gave the row other labels or amounts than proposed.

    Returns:
        False for a row that nobody edited, and for an edit of notes or tags.
    """
    proposed = (row.explanation or {}).get(_PROPOSED)
    if not isinstance(proposed, list):
        return False
    return sorted(_labels(row)) != sorted(str(item) for item in proposed)


def note_confirmed(db: DbSession, rows: Sequence[ImportRow], user_id: UUID, now: datetime) -> None:
    """Count the confirmed proposals of rules, and look for suggestions after a correction.

    Args:
        db: The session that registered the rows. Its other locks are taken.
        rows: The confirmed rows.
        user_id: The person.
        now: The time of the confirmation.
    """
    if any(changed(row) for row in rows):
        queue_suggest(db, now, "correction")
    events = [_event(row) for row in rows]
    count(db, [item for item in events if item is not None], user_id, now)


def _event(row: ImportRow) -> Event | None:
    """Say what a confirmed row means for the rule that proposed it.

    Returns:
        The event, or None when no rule did.
    """
    why = row.explanation or {}
    rule_id = uuid_of(why.get("rule_id"))
    if why.get("step") != "rule" or rule_id is None or row.txn_id is None:
        return None
    action = OVERRIDE if changed(row) else HIT
    return Event(rule_id, row.txn_id, action, structure_of(_labels(row)))


def _labels(row: ImportRow) -> list[str]:
    """Name the parts of the stored proposal.

    Returns:
        One label for each part, in order.
    """
    parts = (row.proposal or {}).get("allocations")
    if not isinstance(parts, list):
        return []
    return [
        part_label(
            part.get("scope_code"),
            part.get("category_code"),
            part.get("subcategory_code"),
            part.get("amount_minor"),
        )
        for part in parts
        if isinstance(part, dict)
    ]
