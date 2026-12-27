"""Read cashback entries, and change a programme."""

from dataclasses import dataclass
from datetime import date
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select, tuple_
from sqlalchemy.orm import Session as DbSession
from sqlalchemy.sql import Select

from moneta.cursors import Mark
from moneta.models import Account, CashbackEntry, CashbackProgram
from moneta.schemas.cashback import EntryView, ProgramView


class ProgramPatch(BaseModel):
    """The fields a programme edit may change. A field that is not sent stays."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(min_length=1, max_length=80)] | None = None
    active: bool | None = None
    default_rate_bp: Annotated[int, Field(ge=0, le=10000)] | None = None
    account_id: UUID | None = None

    @field_validator("name", "active")
    @classmethod
    def _present[Value](cls, value: Value | None) -> Value:
        """Refuse an explicit null. Only the rate and the card can be cleared.

        Returns:
            The value.

        Raises:
            ValueError: The value is null.
        """
        if value is None:
            raise ValueError
        return value


@dataclass(frozen=True)
class EntryQuery:
    """The filters of the entry list."""

    program: str | None = None
    year: int | None = None
    statement_id: UUID | None = None


def program_view(row: CashbackProgram) -> ProgramView:
    """Copy the fields of a programme.

    Returns:
        The document.
    """
    return ProgramView(
        id=str(row.id),
        code=row.code,
        name=row.name,
        active=row.active,
        default_rate_bp=row.default_rate_bp,
        account_id=None if row.account_id is None else str(row.account_id),
    )


def change_program(db: DbSession, program_id: UUID, patch: ProgramPatch) -> str | None:
    """Apply the fields that were sent. A card has one programme.

    Args:
        db: The session. The caller commits.
        program_id: The programme.
        patch: The fields.

    Returns:
        None, or `not_found`, `invalid_body` for an account that is not a card, or `conflict`.
    """
    row = db.get(CashbackProgram, program_id)
    if row is None:
        return "not_found"
    sent = patch.model_fields_set
    if "account_id" in sent:
        refused = _card_refusal(db, program_id, patch.account_id)
        if refused is not None:
            return refused
        row.account_id = patch.account_id
    if "default_rate_bp" in sent:
        row.default_rate_bp = patch.default_rate_bp
    row.name = row.name if patch.name is None else patch.name
    row.active = row.active if patch.active is None else patch.active
    return None


def entry_page(
    db: DbSession, chosen: EntryQuery, after: Mark | None, limit: int
) -> tuple[list[EntryView], Mark | None]:
    """Return one page of entries, newest first, then by id.

    Returns:
        The page, and the place the next page starts after.
    """
    stmt = _filtered(chosen).order_by(CashbackEntry.entry_date.desc(), CashbackEntry.id.desc())
    if after is not None:
        place = tuple_(CashbackEntry.entry_date, CashbackEntry.id)
        stmt = stmt.where(place < tuple_(after.day, after.id))
    window = db.scalars(stmt.limit(limit + 1)).all()
    page = window[:limit]
    nxt = None if len(window) <= limit else Mark(page[-1].entry_date, page[-1].id)
    return [_entry(db, row) for row in page], nxt


def _card_refusal(db: DbSession, program_id: UUID, account_id: UUID | None) -> str | None:
    """Check that an account can take this programme.

    Returns:
        The error code, or None.
    """
    if account_id is None:
        return None
    account = db.get(Account, account_id)
    if account is None or account.kind != "credit_card":
        return "invalid_body"
    other = select(CashbackProgram.id).where(
        CashbackProgram.account_id == account_id, CashbackProgram.id != program_id
    )
    return None if db.scalars(other).first() is None else "conflict"


def _filtered(chosen: EntryQuery) -> Select[CashbackEntry]:
    """Apply the filters.

    Returns:
        The query.
    """
    stmt = select(CashbackEntry)
    if chosen.program is not None:
        named = select(CashbackProgram.id).where(CashbackProgram.code == chosen.program)
        stmt = stmt.where(CashbackEntry.program_id.in_(named))
    if chosen.year is not None:
        first, last = date(chosen.year, 1, 1), date(chosen.year, 12, 31)
        stmt = stmt.where(CashbackEntry.entry_date.between(first, last))
    if chosen.statement_id is not None:
        stmt = stmt.where(CashbackEntry.statement_id == chosen.statement_id)
    return stmt


def _entry(db: DbSession, row: CashbackEntry) -> EntryView:
    """Copy the fields of an entry.

    Returns:
        The document.
    """
    program_code = db.get_one(CashbackProgram, row.program_id).code
    return EntryView(
        id=str(row.id),
        program_id=str(row.program_id),
        program_code=program_code,
        entry_date=row.entry_date,
        merchant=row.merchant,
        base_minor=row.base_minor,
        cashback_minor=row.cashback_minor,
        rate_bp=row.rate_bp,
        source=row.source,
        txn_id=None if row.txn_id is None else str(row.txn_id),
        statement_id=None if row.statement_id is None else str(row.statement_id),
    )
