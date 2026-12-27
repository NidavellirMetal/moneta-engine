"""Which account a file belongs to. The account number is stored only as a keyed hash."""

import hashlib
import hmac
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from moneta.models import Account, ImportBatch
from moneta_contracts.statements import ParsedStatement

_DIGEST = "identifier_hmac"
_LAST4 = "identifier_last4"


@dataclass(frozen=True)
class Identity:
    """An account number as it may be kept: its keyed hash and last four characters."""

    digest: bytes
    last4: str

    def stats(self) -> dict[str, str]:
        """Describe the number on the batch until a person confirms a line of it.

        Returns:
            The two stored fields.
        """
        return {_DIGEST: self.digest.hex(), _LAST4: self.last4}


def identity_of(key: str, hint: str | None) -> Identity | None:
    """Hash the account number that a file names.

    Args:
        key: The identifier key of this installation.
        hint: The number as the file prints it. Spaces and punctuation do not count.

    Returns:
        The identity, or None when the file names no account.
    """
    number = "".join(char for char in hint or "" if char.isalnum()).upper()
    if not number:
        return None
    digest = hmac.new(key.encode(), number.encode(), hashlib.sha256).digest()
    return Identity(digest, number[-4:])


def wrong_account(
    db: DbSession,
    account: Account,
    statement: ParsedStatement,
    identity: Identity | None,
) -> bool:
    """Return whether a file is known to belong to another account.

    A card statement prints no account number, so only the kind of the account can tell.

    Args:
        db: The session.
        account: The account that was chosen.
        statement: The parsed file.
        identity: The account number the file names, if any.

    Returns:
        True when the file must not be staged here.
    """
    if statement.card_statement is not None and account.kind != "credit_card":
        return True
    return identity is not None and _other(db, account, identity.digest)


def learn(db: DbSession, batch: ImportBatch) -> bool:
    """Give the account the number of the file whose line a person confirms.

    The caller holds the account lock when the account has no number yet.

    Args:
        db: The session.
        batch: The batch of the confirmed line.

    Returns:
        False when the number belongs to another account.
    """
    digest = batch.stats.get(_DIGEST)
    if not isinstance(digest, str):
        return True
    account = db.get_one(Account, batch.account_id)
    if _other(db, account, bytes.fromhex(digest)):
        return False
    if account.identifier_hmac is None:
        account.identifier_hmac = bytes.fromhex(digest)
        account.identifier_last4 = str(batch.stats.get(_LAST4))
    return True


def _other(db: DbSession, account: Account, digest: bytes) -> bool:
    """Return whether the number is not this account's.

    Returns:
        True when the account has another number, or has none and another account has this one.
    """
    if account.identifier_hmac is not None:
        return account.identifier_hmac != digest
    stmt = select(Account.id).where(Account.identifier_hmac == digest, Account.id != account.id)
    return db.scalars(stmt).first() is not None
