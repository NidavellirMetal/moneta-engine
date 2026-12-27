"""What a person tells the reports beside the ledger: incomes and settlement adjustments."""

from datetime import date
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import delete, select, text, tuple_
from sqlalchemy.orm import Session as DbSession

from moneta.cursors import Mark
from moneta.models import AuditLog, HouseholdMember, ReferenceIncome, SettlementAdjustment
from moneta.schemas.report_settings import AdjustmentView, IncomeList, IncomeView

_ENTITY = "settlement_adjustment"
_Label = Annotated[str, Field(min_length=1, max_length=80)]
_Amount = Annotated[int, Field(gt=0, le=10**12)]
_Day = Annotated[date, Field(ge=date(2000, 1, 1), le=date(2100, 12, 31))]


class IncomeDraft(BaseModel):
    """A reference income, from a date until the next one."""

    model_config = ConfigDict(extra="forbid")

    label: _Label
    monthly_minor: _Amount
    months_per_year: Annotated[int, Field(ge=1, le=24)] = 14
    valid_from: _Day


class IncomesBody(BaseModel):
    """The whole list. It replaces the stored one."""

    model_config = ConfigDict(extra="forbid")

    items: Annotated[list[IncomeDraft], Field(max_length=100)]

    @model_validator(mode="after")
    def one_for_each_day(self) -> Self:
        """Refuse two incomes that start on the same day.

        Returns:
            This body.

        Raises:
            ValueError: A day is repeated.
        """
        if len({item.valid_from for item in self.items}) != len(self.items):
            message = "one income for each day"
            raise ValueError(message)
        return self


class AdjustmentDraft(BaseModel):
    """An amount the payer owes the payee, outside the ledger. It is a debt, not a payment."""

    model_config = ConfigDict(extra="forbid")

    entry_date: _Day
    label: _Label
    amount_minor: _Amount
    payer_member_id: UUID
    payee_member_id: UUID


def incomes(db: DbSession) -> IncomeList:
    """Return the reference incomes, oldest first."""
    stmt = select(ReferenceIncome).order_by(ReferenceIncome.valid_from, ReferenceIncome.id)
    return IncomeList(
        items=[
            IncomeView(
                label=row.label,
                monthly_minor=row.monthly_minor,
                months_per_year=row.months_per_year,
                valid_from=row.valid_from.isoformat(),
            )
            for row in db.scalars(stmt)
        ]
    )


def replace_incomes(db: DbSession, body: IncomesBody) -> None:
    """Store this list in place of the old one. Two of these calls wait for each other."""
    db.execute(text("LOCK TABLE reference_income IN SHARE ROW EXCLUSIVE MODE"))
    db.execute(delete(ReferenceIncome))
    db.add_all(ReferenceIncome(**item.model_dump()) for item in body.items)


def adjustment_page(
    db: DbSession, after: Mark | None, limit: int
) -> tuple[list[AdjustmentView], Mark | None]:
    """Return one page of adjustments, newest first, then by id.

    Returns:
        The page, and the place the next page starts after.
    """
    place = tuple_(SettlementAdjustment.entry_date, SettlementAdjustment.id)
    stmt = select(SettlementAdjustment).order_by(
        SettlementAdjustment.entry_date.desc(), SettlementAdjustment.id.desc()
    )
    if after is not None:
        stmt = stmt.where(place < tuple_(after.day, after.id))
    window = db.scalars(stmt.limit(limit + 1)).all()
    page = window[:limit]
    nxt = None if len(window) <= limit else Mark(page[-1].entry_date, page[-1].id)
    return [adjustment_view(row) for row in page], nxt


def add_adjustment(
    db: DbSession, body: AdjustmentDraft, user_id: UUID
) -> SettlementAdjustment | None:
    """Store an adjustment between two adults who settle.

    Returns:
        The row, or None when the two are not such adults.
    """
    pair = {body.payer_member_id, body.payee_member_id}
    stmt = select(HouseholdMember.id).where(
        HouseholdMember.id.in_(pair), HouseholdMember.is_settlement_party.is_(True)
    )
    if len(db.scalars(stmt).all()) != 2:
        return None
    row = SettlementAdjustment(**body.model_dump())
    db.add(row)
    db.flush()
    _record(db, row, user_id, "create")
    return row


def drop_adjustment(db: DbSession, adjustment_id: UUID, user_id: UUID) -> bool:
    """Delete an adjustment and keep what it was in the audit log.

    Returns:
        Whether it existed.
    """
    row = db.get(SettlementAdjustment, adjustment_id)
    if row is None:
        return False
    _record(db, row, user_id, "delete")
    db.delete(row)
    return True


def adjustment_view(row: SettlementAdjustment) -> AdjustmentView:
    """Copy an adjustment.

    Returns:
        What the routes send.
    """
    return AdjustmentView(
        id=str(row.id),
        entry_date=row.entry_date.isoformat(),
        label=row.label,
        amount_minor=row.amount_minor,
        payer_member_id=str(row.payer_member_id),
        payee_member_id=str(row.payee_member_id),
    )


def _record(db: DbSession, row: SettlementAdjustment, user_id: UUID, action: str) -> None:
    """Record who changed what is owed. The label stays out."""
    diff = adjustment_view(row).model_dump(exclude={"id", "label"})
    db.add(AuditLog(user_id=user_id, entity=_ENTITY, entity_id=row.id, action=action, diff=diff))
