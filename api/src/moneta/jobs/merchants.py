"""Recompute derived merchant keys after an alias change. Source text stays put."""

from collections.abc import Collection, Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from moneta.jobs.queue import enqueue
from moneta.jobs.refresh import open_batches, queue_batches
from moneta.locks import lock_batches
from moneta.models import Account, ImportRow, Txn
from moneta.pipeline.aliases import stored_aliases
from moneta.rules.document import ruleset_version
from moneta.rules.facts import staged_of
from moneta_contracts.enums import TxnType
from moneta_ingest.normalize import Alias, merchant_key

_KIND = "recompute_merchant_keys"


def queue_recompute(db: DbSession, when: datetime) -> None:
    """Queue one recompute for the ruleset version the alias change just wrote."""
    db.flush()
    payload: dict[str, object] = {"ruleset_version": ruleset_version(db)}
    enqueue(db, _KIND, payload, when)


def recompute(db: DbSession, when: datetime) -> int:
    """Apply the current aliases to every stored merchant key, registered or waiting.

    A waiting row needs a new proposal when its key changes, so its batch is queued again.
    A card keeps the name of its bank debit, so that name changes with the debit. The accounts
    and then the batches are locked first, in the order every writer uses.

    Returns:
        How many keys changed. Descriptions are not written.
    """
    aliases = stored_aliases(db)
    cards = _named_cards(db)
    batches = lock_batches(db, open_batches(db))
    changed = 0
    debits: dict[str, str] = {}
    for txn in db.scalars(select(Txn).order_by(Txn.value_date, Txn.id)):
        key = _key(txn.description_norm, txn.txn_type, txn.amount_minor, aliases)
        if key is None:
            continue
        if txn.txn_type == TxnType.DIRECT_DEBIT:
            debits[txn.merchant_key] = key
        if key != txn.merchant_key:
            txn.merchant_key = key
            changed += 1
    for card in cards:
        name = str(card.settlement_merchant_key)
        card.settlement_merchant_key = debits.get(name, name)
    return changed + _waiting(db, batches, aliases, when)


def _named_cards(db: DbSession) -> Sequence[Account]:
    """Lock the accounts that know the name of their bank debit, in id order.

    Returns:
        Them. The newest debit under that name decides the new one.
    """
    stmt = (
        select(Account)
        .where(Account.settlement_merchant_key.is_not(None))
        .order_by(Account.id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    return db.scalars(stmt).all()


def _waiting(
    db: DbSession,
    batches: Collection[UUID],
    aliases: Sequence[Alias],
    when: datetime,
) -> int:
    """Rewrite the keys of pending rows and queue their refresh.

    Returns:
        How many keys changed.
    """
    stmt = select(ImportRow).where(ImportRow.batch_id.in_(batches), ImportRow.status == "pending")
    touched: set[UUID] = set()
    changed = 0
    for row in db.scalars(stmt.execution_options(populate_existing=True)):
        key = _new_key(row.parsed, aliases)
        if key is None:
            continue
        row.parsed = {**row.parsed, "merchant_key": key}
        touched.add(row.batch_id)
        changed += 1
    queue_batches(db, sorted(touched), when)
    return changed


def _new_key(parsed: dict[str, object], aliases: Sequence[Alias]) -> str | None:
    """Return the key of a staged document when the aliases now give another one.

    Returns:
        The new key, or None when it is the same or the document is incomplete.
    """
    staged = staged_of(parsed)
    if staged is None:
        return None
    key = _key(staged.description, staged.txn_type, staged.amount, aliases)
    return None if key == staged.merchant else key


def _key(norm: str, raw: str, amount_minor: int, aliases: Sequence[Alias]) -> str | None:
    """Compute a merchant key.

    Returns:
        The key, or None when the stored type is not one this build knows.
    """
    try:
        kind = TxnType(raw)
    except ValueError:
        return None
    return merchant_key(norm, kind, amount_minor, aliases)[0]
