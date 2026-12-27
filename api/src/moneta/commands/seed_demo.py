"""`seed-demo` fills an empty database with a synthetic household."""

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from moneta.auth.passwords import hash_password
from moneta.commands import OK, REFUSED, USAGE, Refused
from moneta.commands.database import at_head, database_settings
from moneta.commands.users import one_name, read_password
from moneta.demo.fill import fill
from moneta.models import Account, AppUser, HouseholdMember, ImportBatch, Txn

_FLAG = "--synthetic"


def run(args: tuple[str, ...]) -> int:
    """Create one user, whose password comes from standard input, and their synthetic lines.

    Everything is stored together, or nothing is.

    Returns:
        Zero when the lines are stored.

    Raises:
        Refused: The flag is missing, or the database holds something already.
    """
    if args[:1] != (_FLAG,):
        raise Refused(USAGE, f"seed-demo takes {_FLAG} and a username")
    username = one_name(args[1:], f"seed-demo {_FLAG}")
    url = database_settings().database_url
    hashed = hash_password(read_password(username))
    with at_head(url) as engine, DbSession(engine) as db:
        if _holds_anything(db):
            raise Refused(REFUSED, "database_not_empty")
        user = AppUser(
            username=username, display_name=username, password_hash=hashed, locale="pt-PT"
        )
        db.add(user)
        db.flush()
        filled = fill(db, user.id, datetime.now(UTC))
        db.commit()
    print(f"registered {filled.registered} waiting {filled.waiting}")
    return OK


def _holds_anything(db: DbSession) -> bool:
    """Return whether a person, an account, a file, or a line exists."""
    tables = (AppUser, HouseholdMember, Account, ImportBatch, Txn)
    return any(db.scalar(select(func.count()).select_from(table)) for table in tables)
