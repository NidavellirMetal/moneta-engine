"""A conversion fee follows its purchase: when the purchase is relabelled, so is the fee."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from moneta.ledger.keep import Kept, keep, kept_of
from moneta.ledger.outcome import Outcome
from moneta.ledger.parts import prepared, store
from moneta.locks import lock_txns
from moneta.models import AuditLog, Txn, TxnLink
from moneta.pipeline.labels import Label, as_parents, parts_of_lines
from moneta_classify.link_inherit import inherit
from moneta_contracts.api import AllocationDraft


@dataclass(frozen=True)
class Fee:
    """A fee that has the labels of its purchase."""

    line: Txn
    parent_id: UUID


@dataclass(frozen=True)
class Held:
    """Locked lines, and the fees that follow them."""

    lines: dict[UUID, Txn]
    fees: tuple[Fee, ...]


def lock_lines(db: DbSession, txn_ids: Collection[UUID]) -> Held:
    """Lock lines that will be relabelled, and their fees, in one order.

    A fee follows while its labels are those of the purchase. One that a person gave labels of
    its own does not, and neither does one that is relabelled itself.

    Args:
        db: The session that will hold the locks. Nothing is relabelled yet.
        txn_ids: The lines.

    Returns:
        The lines that exist, and the fees that follow them.
    """
    wanted = set(txn_ids)
    found = lock_txns(db, wanted | set(_fees(db, wanted)))
    linked = {
        fee: parent
        for fee, parent in _fees(db, wanted).items()
        if fee in found and fee not in wanted
    }
    labels = parts_of_lines(db, {*linked, *linked.values()})
    fees = tuple(
        Fee(found[fee], parent)
        for fee, parent in sorted(linked.items())
        if _codes(labels.get(fee, ())) == _codes(_weighted(labels.get(parent, ())))
    )
    return Held({key: txn for key, txn in found.items() if key in wanted}, fees)


def follow(db: DbSession, held: Held, user_id: UUID, now: datetime) -> None:
    """Give each following fee the labels its purchase has now, split in the same ratio.

    Args:
        db: The session that holds the locks and has relabelled the purchases.
        held: What `lock_lines` returned.
        user_id: The person who relabelled the purchases.
        now: The time of the change.
    """
    if not held.fees:
        return
    db.flush()
    ids = {fee.line.id for fee in held.fees}
    labels = parts_of_lines(db, ids | {fee.parent_id for fee in held.fees})
    kept = kept_of(db, ids)
    for fee in held.fees:
        copied = inherit(fee.line.amount_minor, as_parents(labels.get(fee.parent_id, ())))
        drafts = [item.draft for item in copied]
        if _changed(drafts, labels[fee.line.id]):
            _relabel(db, fee.line, drafts, kept[fee.line.id])
            fee.line.updated_at = now
            db.add(_entry(fee, user_id))


def _fees(db: DbSession, parents: Collection[UUID]) -> dict[UUID, UUID]:
    """Read the conversion fees that are linked to some purchases.

    Returns:
        The purchase of each fee.
    """
    stmt = select(TxnLink.from_txn_id, TxnLink.to_txn_id).where(
        TxnLink.link_type == "fx_fee", TxnLink.to_txn_id.in_(parents)
    )
    return dict(db.execute(stmt).all())


def _codes(labels: Sequence[Label]) -> set[tuple[str, str, str | None]]:
    """Name the labels of a line.

    Returns:
        The scope, category, and subcategory of its parts.
    """
    return {(item.scope_code, item.category_code, item.subcategory_code) for item in labels}


def _weighted(labels: Sequence[Label]) -> list[Label]:
    """Leave out the parts of zero, which a fee does not copy.

    Returns:
        The other parts.
    """
    return [item for item in labels if item.amount_minor != 0]


def _changed(drafts: Sequence[AllocationDraft], labels: Sequence[Label]) -> bool:
    """Return whether a fee would get other parts than it has.

    Returns:
        False too when the purchase has nothing to copy.
    """
    new = [_quad(item) for item in drafts]
    return bool(new) and new != [_quad(item) for item in labels]


def _quad(part: AllocationDraft | Label) -> tuple[str, str, str | None, int]:
    """Return the labels and the amount of a part.

    Returns:
        Scope, category, subcategory, and amount.
    """
    return part.scope_code, part.category_code, part.subcategory_code, part.amount_minor


def _relabel(db: DbSession, line: Txn, drafts: list[AllocationDraft], held: Sequence[Kept]) -> None:
    """Replace the parts of a fee. Its tags and notes stay.

    Raises:
        ValueError: The labels of the purchase cannot be read back.
    """
    ready = prepared(db, line.amount_minor, drafts)
    if isinstance(ready, Outcome):
        raise ValueError(ready.code)
    store(db, line.id, keep(ready, held))


def _entry(fee: Fee, user_id: UUID) -> AuditLog:
    """Record that the fee followed.

    Returns:
        The entry. It names the purchase.
    """
    diff: dict[str, object] = {"purchase": str(fee.parent_id)}
    return AuditLog(
        user_id=user_id, entity="txn", entity_id=fee.line.id, action="follow", diff=diff
    )
