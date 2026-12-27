"""The labels of an inbox row, as proposed and as they are now."""

from moneta.models import ImportRow
from moneta.rules.feedback import part_label

PROPOSED = "proposed"


def labels_of(row: ImportRow) -> list[str]:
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


def changed(row: ImportRow) -> bool:
    """Return whether a person gave the row other labels or amounts than proposed.

    Returns:
        False for a row that nobody edited, and for an edit of notes or tags.
    """
    proposed = (row.explanation or {}).get(PROPOSED)
    if not isinstance(proposed, list):
        return False
    return sorted(labels_of(row)) != sorted(str(item) for item in proposed)
