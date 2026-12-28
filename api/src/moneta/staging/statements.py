"""Store the statement that a card file prints. Its totals are not ledger lines."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from moneta.models import Account, CashbackProgram, ImportBatch, Statement
from moneta_contracts.statements import CardStatementTotals, ParsedStatement

_PROGRAMME = "programme"


def store_statement(
    db: DbSession,
    account: Account,
    batch: ImportBatch,
    parsed: ParsedStatement,
) -> bool:
    """Insert the statement of a card file, once for each account and period.

    The caller holds the account lock. A file without a period stores nothing.

    Args:
        db: The session.
        account: The card account.
        batch: The batch of the file.
        parsed: The parsed file.

    Returns:
        Whether a statement was inserted.
    """
    built = _built(account, batch, parsed)
    if built is None or _stored(db, account.id, built):
        return False
    db.add(built)
    _name_programme(db, account, batch, parsed)
    db.flush()
    return True


def statement_of_batch(db: DbSession, batch_id: UUID) -> UUID | None:
    """Return the statement that a batch stored.

    Returns:
        Its id, or None.
    """
    return db.scalars(select(Statement.id).where(Statement.batch_id == batch_id)).first()


def programme_of(batch: ImportBatch) -> str | None:
    """Return the cashback programme of a card file.

    Returns:
        Its code, or None when the file printed no cashback.
    """
    found = batch.stats.get(_PROGRAMME)
    return found if isinstance(found, str) else None


def _built(account: Account, batch: ImportBatch, parsed: ParsedStatement) -> Statement | None:
    """Copy the printed totals.

    Returns:
        The unsaved row, or None when the file is no card statement or has no period.
    """
    totals = parsed.card_statement
    if totals is None or parsed.period_start is None or parsed.period_end is None:
        return None
    return Statement(
        account_id=account.id,
        batch_id=batch.id,
        period_start=parsed.period_start,
        period_end=parsed.period_end,
        **_figures(totals, parsed),
    )


def _figures(totals: CardStatementTotals, parsed: ParsedStatement) -> dict[str, object]:
    """Read the columns that the totals fill.

    Returns:
        The values. A file without a statement date was issued when its period ended.
    """
    values: dict[str, object] = totals.model_dump()
    values["statement_date"] = totals.statement_date or parsed.period_end
    return values


def _stored(db: DbSession, account_id: UUID, built: Statement) -> bool:
    """Return whether the account already has a statement that ends on this day.

    Returns:
        True when it does.
    """
    stmt = select(Statement.id).where(
        Statement.account_id == account_id,
        Statement.period_end == built.period_end,
    )
    return db.scalars(stmt).first() is not None


def _name_programme(
    db: DbSession,
    account: Account,
    batch: ImportBatch,
    parsed: ParsedStatement,
) -> None:
    """Find or create the programme of the card, and name it on the batch."""
    totals = parsed.card_statement
    if totals is None or totals.cashback_reported_minor is None:
        return
    found = _programme(db, account, parsed.institution)
    batch.stats = batch.stats | {_PROGRAMME: found.code}


def _programme(db: DbSession, account: Account, institution: str) -> CashbackProgram:
    """Return the programme of the account, or the one of the issuer, creating it if needed.

    A programme belongs to one card. A second card of the issuer gets a programme of its own.

    Returns:
        The programme. A migrated one is used as it is.
    """
    own = select(CashbackProgram).where(CashbackProgram.account_id == account.id)
    code = institution.lower()
    named = select(CashbackProgram).where(CashbackProgram.code == code)
    found = db.scalars(own).first()
    if found is not None:
        return found
    issuer = db.scalars(named).first()
    if issuer is not None and issuer.account_id is None:
        issuer.account_id = account.id
        return issuer
    built = CashbackProgram(code=code, name=institution, active=True, account_id=account.id)
    if issuer is not None:
        built.code = f"{code}_{account.id.hex[:8]}"
        built.name = f"{institution} · {account.name}"
    db.add(built)
    return built
