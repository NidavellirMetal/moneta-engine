"""What a confirmation changes besides the lines it registers, and the locks that needs."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from moneta.locks import lock_account, lock_batches
from moneta.models import Account, ImportBatch, ImportRow, Statement
from moneta.reading import uuid_of
from moneta.staging.identity import learn
from moneta.staging.links import write_links
from moneta.staging.settle import settle, settled_by


def prepare(db: DbSession, row_ids: Sequence[UUID]) -> None:
    """Take the locks a confirmation needs: accounts first, then batches.

    An account is locked only when the confirmation may write to it. A statement belongs to
    the batch of its file, so that batch is locked with the batches of the rows.

    Args:
        db: The session.
        row_ids: The rows the person named.
    """
    wanted = select(ImportRow.batch_id).where(ImportRow.id.in_(row_ids))
    batches = set(db.scalars(wanted))
    statements = [uuid_of(item) for item in db.scalars(settled_by(row_ids))]
    accounts = _unnumbered(db, batches) | _unnamed(db, statements)
    for account_id in sorted(accounts):
        lock_account(db, account_id)
    owners = select(Statement.batch_id).where(Statement.id.in_(statements))
    lock_batches(db, batches | {item for item in db.scalars(owners) if item is not None})


def accepted(db: DbSession, rows: Sequence[ImportRow]) -> bool:
    """Apply what confirmed rows say beyond their own lines.

    The account learns its number, links are written, and a statement is settled.

    Args:
        db: The session that registered the rows.
        rows: The rows.

    Returns:
        False when a file is known to belong to another account. Nothing should be kept then.
    """
    batch_ids = {row.batch_id for row in rows}
    if not all(learn(db, db.get_one(ImportBatch, batch_id)) for batch_id in batch_ids):
        return False
    write_links(db, rows)
    settle(db, rows)
    return True


def _unnumbered(db: DbSession, batch_ids: set[UUID]) -> set[UUID]:
    """Find the accounts that may learn their number.

    Returns:
        Their ids.
    """
    stmt = (
        select(Account.id)
        .join(ImportBatch, ImportBatch.account_id == Account.id)
        .where(ImportBatch.id.in_(batch_ids), Account.identifier_hmac.is_(None))
        .where(ImportBatch.stats.has_key("identifier_hmac"))
    )
    return set(db.scalars(stmt))


def _unnamed(db: DbSession, statement_ids: list[UUID | None]) -> set[UUID]:
    """Find the cards of these statements that may learn their debit name.

    Returns:
        Their ids.
    """
    stmt = (
        select(Account.id)
        .join(Statement, Statement.account_id == Account.id)
        .where(Statement.id.in_(statement_ids), Account.settlement_merchant_key.is_(None))
    )
    return set(db.scalars(stmt))
