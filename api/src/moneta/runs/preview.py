"""Build a reclassify preview. Registered lines stay as they are."""

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import batched
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession
from sqlalchemy.sql import Select

from moneta.ledger.links import derived
from moneta.ledger.outcome import Outcome
from moneta.models import ReclassifyItem, ReclassifyRun, Rule, Txn
from moneta.rules.actor import Actor
from moneta.rules.document import ruleset_version
from moneta.runs.bodies import RunBody, Window
from moneta.runs.parts import fingerprint, same, scope_change
from moneta.runs.score import proposed, rule_of
from moneta.runs.snapshots import Part, snapshots
from moneta_classify.rule_eval import CompiledRuleset

_STATUSES = {"not_found": 404}
_CHUNK = 500


@dataclass(frozen=True)
class _Mark:
    """How one line sits against the preview."""

    kind: str
    before: list[Part]
    after: list[Part]
    moved: bool


def open_run(db: DbSession, actor: Actor, body: RunBody) -> Outcome:
    """Store the lines a rule change would relabel. Nothing is allocated.

    Returns:
        The preview, or a refusal.
    """
    rule = rule_of(db, body.rule_id) if body.kind == "rule" else None
    if isinstance(rule, str):
        return Outcome(_STATUSES.get(rule, 422), rule, {})
    version = ruleset_version(db)
    counts, rows = _scan(db, body, rule)
    digest = fingerprint([(str(txn.id), before) for txn, before, _after, _moved in rows])
    run = ReclassifyRun(
        kind=body.kind,
        rule_id=body.rule_id if body.kind == "rule" else None,
        rule_version=_version(db, body),
        ruleset_version=version,
        filter=_filter(body.filter),
        status="previewed",
        counts=_stored(counts),
        result_hash=digest,
        created_by=actor.user_id,
    )
    db.add(run)
    db.flush()
    _items(db, run.id, rows)
    return Outcome(201, None, view_of(run))


def view_of(run: ReclassifyRun) -> dict[str, object]:
    """Copy a run for a response.

    Returns:
        The preview document.
    """
    body: dict[str, object] = {}
    body["id"] = str(run.id)
    body["kind"] = run.kind
    body["status"] = run.status
    body["result_hash"] = run.result_hash.hex()
    body["counts"] = run.counts
    body["ruleset_version"] = run.ruleset_version
    body["rule_id"] = None if run.rule_id is None else str(run.rule_id)
    return body


_Change = tuple[Txn, list[Part], list[Part], bool]


def _scan(
    db: DbSession,
    body: RunBody,
    rule: CompiledRuleset | None,
) -> tuple[dict[str, int], list[_Change]]:
    """Score every line in the window, some hundred at a time.

    Returns:
        The counts and the lines that would change.
    """
    counts = _zero()
    rows: list[_Change] = []
    for txns in batched(db.scalars(_window(body.filter)).all(), _CHUNK, strict=False):
        for txn, mark in _judge(db, txns, rule, body.filter.include_manual):
            _tally(counts, mark)
            if mark.kind == "change":
                rows.append((txn, mark.before, mark.after, mark.moved))
    return counts, rows


def _judge(
    db: DbSession,
    txns: Sequence[Txn],
    rule: CompiledRuleset | None,
    include_manual: bool,
) -> list[tuple[Txn, _Mark]]:
    """Classify lines as linked, manual, unchanged, or a change.

    Returns:
        Each line with its mark. Nothing is written.
    """
    ids = [txn.id for txn in txns]
    current = snapshots(db, ids)
    linked = set(db.scalars(select(Txn.id).where(Txn.id.in_(ids), derived())))
    marks = {
        txn.id: _Mark(kind, current.get(txn.id, []), [], False)
        for txn in txns
        if (kind := _skipped(txn.id in linked, current.get(txn.id, []), include_manual))
    }
    after = proposed(db, [txn for txn in txns if txn.id not in marks], current, rule)
    return [
        (txn, marks.get(txn.id) or _compare(current[txn.id], after.get(txn.id))) for txn in txns
    ]


def _skipped(linked: bool, parts: list[Part], include_manual: bool) -> str:
    """Say why a line is not scored.

    Returns:
        `linked`, `manual`, or an empty text for a line to score.
    """
    if linked:
        return "linked"
    by_hand = any(part["source"] == "manual" for part in parts)
    return "manual" if by_hand and not include_manual else ""


def _compare(before: list[Part], after: list[Part] | None) -> _Mark:
    """Compare a line with its new parts.

    Returns:
        `same` or `change`.
    """
    if after is None or same(before, after):
        return _Mark("same", before, before, False)
    return _Mark("change", before, after, scope_change(before, after))


def _window(chosen: Window) -> Select[Txn]:
    """Select the registered lines inside the filter.

    Returns:
        The statement.
    """
    stmt = select(Txn).where(Txn.value_date >= chosen.start, Txn.value_date <= chosen.end)
    if chosen.account_ids:
        stmt = stmt.where(Txn.account_id.in_(chosen.account_ids))
    return stmt.order_by(Txn.value_date, Txn.id)


def _items(
    db: DbSession,
    run_id: UUID,
    rows: list[_Change],
) -> None:
    """Store one item per line that would change."""
    for txn, before, after, moved in rows:
        before_doc: dict[str, object] = {"parts": before}
        after_doc: dict[str, object] = {"parts": after, "scope_change": moved}
        db.add(
            ReclassifyItem(
                run_id=run_id,
                txn_id=txn.id,
                before=before_doc,
                after=after_doc,
                applied=False,
            )
        )


def _tally(counts: dict[str, int], mark: _Mark) -> None:
    """Add one line to the counts."""
    if mark.kind == "linked":
        counts["skipped_linked"] += 1
        return
    if mark.kind == "manual":
        counts["skipped_manual"] += 1
        return
    if mark.kind == "change":
        counts["would_change"] += 1
        if mark.moved:
            counts["scope_changes"] += 1
        return
    counts["unchanged"] += 1


def _version(db: DbSession, body: RunBody) -> int | None:
    """Return the rule version a single-rule preview used.

    Returns:
        The version, or None for a ruleset preview.
    """
    if body.kind != "rule" or body.rule_id is None:
        return None
    row = db.get(Rule, body.rule_id)
    if row is None:
        return None
    return row.version


def _filter(chosen: Window) -> dict[str, object]:
    """Store the filter that produced the preview.

    Returns:
        The JSON object.
    """
    stored: dict[str, object] = {}
    stored["from"] = chosen.start.isoformat()
    stored["to"] = chosen.end.isoformat()
    stored["include_manual"] = chosen.include_manual
    if chosen.account_ids:
        stored["account_ids"] = [str(item) for item in chosen.account_ids]
    return stored


def _zero() -> dict[str, int]:
    """Return the five counts a preview reports.

    Returns:
        Zeroed counts.
    """
    return {
        "would_change": 0,
        "scope_changes": 0,
        "unchanged": 0,
        "skipped_manual": 0,
        "skipped_linked": 0,
    }


def _stored(counts: dict[str, int]) -> dict[str, object]:
    """Copy counts into the JSON column.

    Returns:
        The stored object.
    """
    stored: dict[str, object] = {}
    for key, value in counts.items():
        stored[key] = value
    return stored
