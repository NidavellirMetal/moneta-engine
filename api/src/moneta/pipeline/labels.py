"""The confirmed parts of registered lines, read in one query for many lines."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.orm import Session as DbSession

from moneta.models import Allocation, Category, Scope, Subcategory
from moneta_classify.link_model import ParentPart

_CONFIRMED = Decimal("1.000")


@dataclass(frozen=True)
class Label:
    """One confirmed part, by code."""

    scope_code: str
    category_code: str
    subcategory_code: str | None
    amount_minor: int
    confidence: Decimal


def coded_parts(
    txn_ids: Collection[UUID],
) -> Select[Allocation, str, str, str | None]:
    """Select the parts of some registered lines with the codes of their labels.

    Returns:
        The query: the part, its scope, its category, and its subcategory, in position order.
    """
    return (
        select(Allocation, Scope.code, Category.code, Subcategory.code)
        .join(Scope, Scope.id == Allocation.scope_id)
        .join(Category, Category.id == Allocation.category_id)
        .outerjoin(Subcategory, Subcategory.id == Allocation.subcategory_id)
        .where(Allocation.txn_id.in_(txn_ids))
        .order_by(Allocation.txn_id, Allocation.position)
    )


def parts_of_lines(db: DbSession, txn_ids: Collection[UUID]) -> dict[UUID, list[Label]]:
    """Read the parts of some registered lines.

    A part that no machine scored counts as certain.

    Returns:
        The parts of each line that has any, in their order.
    """
    found: dict[UUID, list[Label]] = {}
    if not txn_ids:
        return found
    for part, scope, category, detail in db.execute(coded_parts(txn_ids)):
        confidence = _CONFIRMED if part.confidence is None else part.confidence
        label = Label(scope, category, detail, part.amount_minor, confidence)
        found.setdefault(part.txn_id, []).append(label)
    return found


def as_parents(labels: Sequence[Label]) -> tuple[ParentPart, ...]:
    """Copy confirmed parts into the shape a child inherits.

    Returns:
        The parent parts.
    """
    return tuple(
        ParentPart(
            item.scope_code,
            item.category_code,
            item.amount_minor,
            item.confidence,
            item.subcategory_code,
        )
        for item in labels
    )


def parent_parts(allocations: list[dict[str, object]]) -> list[ParentPart]:
    """Read decided allocations as the parts a child copies.

    Returns:
        The parts, each certain.
    """
    found: list[ParentPart] = []
    for item in allocations:
        detail = item.get("subcategory_code")
        amount = item.get("amount_minor")
        if isinstance(amount, int):
            found.append(
                ParentPart(
                    str(item.get("scope_code")),
                    str(item.get("category_code")),
                    amount,
                    _CONFIRMED,
                    detail if isinstance(detail, str) else None,
                )
            )
    return found
