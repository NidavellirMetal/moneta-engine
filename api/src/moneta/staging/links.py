"""Write the fee and refund links that were proposed, once both lines are registered."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import Text, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session as DbSession

from moneta.locks import lock_txns
from moneta.models import ImportRow, TxnLink
from moneta.reading import uuid_of

_WRITTEN = ("fx_fee", "refund")


def write_links(db: DbSession, rows: Sequence[ImportRow]) -> None:
    """Link each confirmed row to its purchase, and each earlier child to a row just confirmed.

    A purchase that was skipped or reverted gets no link.

    Args:
        db: The session that registered the rows.
        rows: The rows, with their registered line.
    """
    own = {str(row.id): row.txn_id for row in rows}
    children = [*rows, *_waiting(db, list(own))]
    wanted = [_wanted(db, child, own) for child in children]
    _insert(db, [item for item in wanted if item is not None])


def _insert(db: DbSession, found: list[tuple[UUID, UUID, str]]) -> None:
    """Write the links whose purchase is still there. A line keeps one link of each type."""
    registered = lock_txns(db, {parent for _child, parent, _kind in found})
    values = [
        {"from_txn_id": child, "to_txn_id": parent, "link_type": kind, "created_by": "auto"}
        for child, parent, kind in found
        if parent in registered
    ]
    if values:
        keys = [TxnLink.from_txn_id, TxnLink.link_type]
        db.execute(insert(TxnLink).values(values).on_conflict_do_nothing(index_elements=keys))


def _waiting(db: DbSession, row_ids: list[str]) -> Sequence[ImportRow]:
    """Read the registered children of these rows.

    Returns:
        Them.
    """
    parent = func.jsonb_extract_path_text(ImportRow.proposal, "link", "parent_row_id", type_=Text)
    stmt = select(ImportRow).where(ImportRow.status == "confirmed", parent.in_(row_ids))
    return db.scalars(stmt).all()


def _wanted(
    db: DbSession,
    child: ImportRow,
    own: dict[str, UUID | None],
) -> tuple[UUID, UUID, str] | None:
    """Name the link a registered row proposed.

    Returns:
        The child line, the purchase, and the type, or None when there is nothing to write.
    """
    link = (child.proposal or {}).get("link")
    if not isinstance(link, dict) or link.get("type") not in _WRITTEN or child.txn_id is None:
        return None
    parent = _parent(db, link, own)
    return None if parent is None else (child.txn_id, parent, str(link["type"]))


def _parent(db: DbSession, link: dict[str, object], own: dict[str, UUID | None]) -> UUID | None:
    """Return the registered line that a link names, directly or through its inbox row.

    Returns:
        Its id, or None when it is not registered.
    """
    direct = uuid_of(link.get("parent_txn_id"))
    row_id = uuid_of(link.get("parent_row_id"))
    if direct is not None or row_id is None:
        return direct
    if str(row_id) in own:
        return own[str(row_id)]
    found = db.get(ImportRow, row_id)
    return None if found is None else found.txn_id
