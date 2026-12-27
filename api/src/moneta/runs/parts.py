"""Compare stored parts, and read them back. Nothing here changes a line."""

from hashlib import sha256

from moneta.ledger.keep import Kept
from moneta.reading import uuid_of
from moneta_contracts.api import AllocationDraft
from moneta_contracts.enums import AllocationSource

_SOURCES = {
    "rule": AllocationSource.RULE,
    "history": AllocationSource.HISTORY,
    "model": AllocationSource.MODEL,
    "manual": AllocationSource.MANUAL,
    "legacy": AllocationSource.LEGACY,
    "inherited": AllocationSource.INHERITED,
    "template": AllocationSource.TEMPLATE,
}


def same(before: list[dict[str, object]], after: list[dict[str, object]]) -> bool:
    """Return whether two snapshots name the same scopes, labels, and amounts."""
    return _signature(before) == _signature(after)


def untouched(before: list[dict[str, object]], now: list[dict[str, object]]) -> bool:
    """Return whether nobody changed a line since it was copied.

    A tag, a note, a beneficiary, and a label set by hand all count as a change.
    """
    return sorted(map(_content, before)) == sorted(map(_content, now))


def scope_change(before: list[dict[str, object]], after: list[dict[str, object]]) -> bool:
    """Return whether any scope would own another amount of the line.

    A split inside one scope changes nobody's share.
    """
    return _shares(before) != _shares(after)


def fingerprint(rows: list[tuple[str, list[dict[str, object]]]]) -> bytes:
    """Hash allocation identity so a later edit no longer matches the preview.

    Returns:
        The sha256 digest.
    """
    lines = [f"{txn_id}|{_bits(parts)}" for txn_id, parts in sorted(rows)]
    return sha256("\n".join(lines).encode()).digest()


def draft_of(part: dict[str, object]) -> AllocationDraft:
    """Build a draft from a stored part.

    Returns:
        The draft. An unknown source falls back to the model source.
    """
    return AllocationDraft(
        scope_code=text_of(part, "scope_code"),
        category_code=text_of(part, "category_code"),
        subcategory_code=_sub(part),
        amount_minor=amount_of(part),
        source=source_of(part),
        tags=[],
    )


def parts_of(doc: dict[str, object]) -> list[dict[str, object]]:
    """Read the part list stored on a preview item.

    Returns:
        The objects. A missing list is empty.
    """
    raw = doc.get("parts")
    if not isinstance(raw, list):
        return []
    found: list[dict[str, object]] = []
    for item in raw:
        if isinstance(item, dict):
            found.append(item)
    return found


def text_of(part: dict[str, object], key: str) -> str:
    """Read a string field.

    Returns:
        The text, or an empty string.
    """
    value = part.get(key)
    if isinstance(value, str):
        return value
    return ""


def amount_of(part: dict[str, object]) -> int:
    """Read an amount.

    Returns:
        The amount, or zero when the field is absent.
    """
    value = part.get("amount_minor")
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return 0


def source_of(part: dict[str, object]) -> AllocationSource:
    """Read the allocation source.

    Returns:
        The source, or model when the field is absent.
    """
    value = part.get("source")
    if isinstance(value, str):
        return _SOURCES.get(value, AllocationSource.MODEL)
    return AllocationSource.MODEL


def kept_in(part: dict[str, object]) -> Kept:
    """Read what a stored part carries beside its labels.

    Returns:
        The tags, the note, and the beneficiary. A missing field is empty.
    """
    raw = part.get("tags")
    tags = [uuid_of(item) for item in raw] if isinstance(raw, list) else []
    return Kept(
        tuple(tag for tag in tags if tag is not None),
        text_of(part, "note") or None,
        uuid_of(part.get("beneficiary_id")),
    )


def stored_kept(item: Kept) -> dict[str, object]:
    """Write what a part carries beside its labels.

    Returns:
        The stored fields.
    """
    person = item.beneficiary_id
    return {
        "tags": [str(tag) for tag in item.tags],
        "note": item.note,
        "beneficiary_id": None if person is None else str(person),
    }


def _sub(part: dict[str, object]) -> str | None:
    """Return a subcategory code, or None when the part has none."""
    value = text_of(part, "subcategory_code")
    if value:
        return value
    return None


def _signature(parts: list[dict[str, object]]) -> tuple[tuple[str, str, str, int], ...]:
    """Collapse parts to comparable tuples.

    Returns:
        The sorted tuples.
    """
    return tuple(sorted(_quad(part) for part in parts))


def _quad(part: dict[str, object]) -> tuple[str, str, str, int]:
    """Return the fields that decide whether a line changed.

    Returns:
        Scope, category, subcategory, and amount.
    """
    return (
        text_of(part, "scope_code"),
        text_of(part, "category_code"),
        text_of(part, "subcategory_code"),
        amount_of(part),
    )


def _shares(parts: list[dict[str, object]]) -> dict[str, int]:
    """Add the amounts of each scope.

    Returns:
        The totals that are not zero, by scope code.
    """
    found: dict[str, int] = {}
    for part in parts:
        scope = text_of(part, "scope_code")
        found[scope] = found.get(scope, 0) + amount_of(part)
    return {scope: amount for scope, amount in found.items() if amount}


def _bits(parts: list[dict[str, object]]) -> str:
    """Render the identity of each part.

    Returns:
        A stable string.
    """
    return ",".join(sorted(f"{text_of(part, 'id')}:{_content(part)}" for part in parts))


def _content(part: dict[str, object]) -> str:
    """Render what a person can change on one part, without its id.

    Returns:
        A stable string.
    """
    kept = kept_in(part)
    tags = sorted(str(tag) for tag in kept.tags)
    return repr((_quad(part), text_of(part, "source"), tags, kept.note, str(kept.beneficiary_id)))
