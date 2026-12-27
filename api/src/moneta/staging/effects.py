"""What a confirmation changes besides the lines it registers, and the locks that needs."""

from collections.abc import Collection
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from moneta.locks import lock_account, lock_batches
from moneta.models import Account, ImportBatch, ImportRow
from moneta.staging.identity import learn


def prepare(db: DbSession, row_ids: Collection[UUID]) -> None:
    """Take the locks a confirmation needs before it locks a batch.

    An account is locked only when the confirmation may write to it.

    Args:
        db: The session.
        row_ids: The rows the person named.
    """
    wanted = select(ImportRow.batch_id).where(ImportRow.id.in_(row_ids))
    stmt = (
        select(Account.id)
        .join(ImportBatch, ImportBatch.account_id == Account.id)
        .where(ImportBatch.id.in_(wanted), Account.identifier_hmac.is_(None))
        .where(ImportBatch.stats.has_key("identifier_hmac"))
    )
    for account_id in sorted(set(db.scalars(stmt))):
        lock_account(db, account_id)
    lock_batches(db, set(db.scalars(wanted)))


def accepted(db: DbSession, batch_ids: Collection[UUID]) -> bool:
    """Apply what the batches of the confirmed lines say about their accounts.

    Args:
        db: The session that registered the lines.
        batch_ids: Their batches.

    Returns:
        False when a file is known to belong to another account.
    """
    return all(learn(db, db.get_one(ImportBatch, batch_id)) for batch_id in batch_ids)
