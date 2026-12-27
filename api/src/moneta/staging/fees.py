"""A conversion fee in the inbox follows its purchase when a person relabels the purchase."""

from sqlalchemy.orm import Session as DbSession

from moneta.models import ImportRow
from moneta.pipeline.document import proposal_digest
from moneta.pipeline.labels import parent_parts
from moneta.staging.groups import members_of
from moneta_classify.link_inherit import inherit


def carry_edit(
    db: DbSession, purchase: ImportRow, parts: list[dict[str, object]]
) -> list[ImportRow]:
    """Give the fees of an edited purchase its labels, split in the same ratio.

    A fee that a person edited keeps its own labels.

    Args:
        db: The session. It holds the lock of the batch.
        purchase: The edited row, with its new proposal.
        parts: The new parts of the purchase.

    Returns:
        The rows that changed.
    """
    db.flush()
    fees = [row for row in members_of(db, purchase) if _follows(row, purchase)]
    for fee in fees:
        copied = inherit(_amount(fee), parent_parts(parts))
        _propose(fee, [item.draft.model_dump(mode="json") for item in copied])
    return fees


def _follows(row: ImportRow, purchase: ImportRow) -> bool:
    """Return whether a row still has the labels that its purchase gave it."""
    link = (row.proposal or {}).get("link")
    parent = link.get("parent_row_id") if isinstance(link, dict) else None
    return not row.edited and parent == str(purchase.id)


def _amount(row: ImportRow) -> int:
    """Return the amount of a parsed line, in minor units."""
    value = row.parsed.get("amount_minor")
    return value if isinstance(value, int) else 0


def _propose(row: ImportRow, parts: list[dict[str, object]]) -> None:
    """Replace the parts and the hash. A purchase of zero has nothing to copy."""
    if not parts:
        return
    digest = proposal_digest(parts)
    row.proposal = {**(row.proposal or {}), "allocations": parts, "hash": digest.hex()}
    row.proposal_hash = digest
