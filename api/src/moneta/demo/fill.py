"""Register a year of synthetic lines through the import and the confirmation of the product."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from moneta.commands import UNEXPECTED, Refused
from moneta.demo.habits import CARD, HOUSE, NEW, OWN, Habit, Label
from moneta.demo.household import Household, settle_in
from moneta.demo.months import Month, bank, card, card_debit, due, months_before
from moneta.ledger.bodies import ManualEntry
from moneta.ledger.entry import manual_entry
from moneta.models import Account, ImportRow, Scope, Txn
from moneta.rules.actor import Actor
from moneta.rules.bodies import RuleBody
from moneta.rules.store import create_rule
from moneta.staging.bodies import BulkConfirm, ConfirmItem, ProposalEdit
from moneta.staging.confirm import confirm_many
from moneta.staging.inbox import edit_row
from moneta.staging.stage import Upload, stage_file
from moneta_contracts.api import AllocationDraft, Attestation, ScopeAttestation
from moneta_contracts.enums import AllocationSource, TxnType
from moneta_contracts.statements import ParsedStatement

# A year to compare with, and one more month that waits in the inbox.
_CONFIRMED = 13


@dataclass(frozen=True)
class Filled:
    """How many lines the demonstration holds."""

    registered: int
    waiting: int


@dataclass(frozen=True)
class _File:
    """One synthetic file: its account, its lines, and what each line is."""

    account: Account
    name: str
    statement: ParsedStatement
    habits: Sequence[Habit]


def fill(db: DbSession, user_id: UUID, now: datetime) -> Filled:
    """Fill an empty household. The caller commits, so a failure leaves nothing.

    Returns:
        The counts.
    """
    months = months_before(now.date(), _CONFIRMED + 1)
    household = settle_in(db, months[0].first)
    actor = Actor(user_id, now)
    _rule(db, actor)
    for month in months[:-1]:
        for item in _files(household, month, ()):
            _confirm(db, household, item, actor, _stage(db, item, actor))
        _cash(db, household, month, actor)
    waiting = sum(len(_stage(db, item, actor)) for item in _files(household, months[-1], NEW))
    # A withdrawal also registers its cash side, so the ledger is counted.
    registered = db.scalar(select(func.count()).select_from(Txn))
    return Filled(registered or 0, waiting)


def _files(household: Household, month: Month, extra: Sequence[Habit]) -> list[_File]:
    """Write the three files of a month. The house account pays the card of the month before.

    Returns:
        The files.
    """
    house = [*HOUSE, *extra]
    if month.index:
        before = months_before(month.first, 1)[0]
        paid = Month(before.first, month.index - 1)
        house.append(card_debit(due(CARD, paid), paid))
    spent, joint, own = due(CARD, month), due(house, month), due(OWN, month)
    label = f"{month.first:%Y-%m}"
    return [
        _File(household.card, f"cartao-{label}.pdf", card(spent, month), spent),
        _File(household.house, f"casa-{label}.xls", bank(joint, month), joint),
        _File(household.own, f"ada-{label}.xls", bank(own, month), own),
    ]


def _stage(db: DbSession, item: _File, actor: Actor) -> list[ImportRow]:
    """Put a file in the inbox.

    Returns:
        Its rows, in the order of the file.
    """
    kind = item.name.rpartition(".")[2]
    upload = Upload(item.name, kind, item.name.encode(), item.statement)
    batch = stage_file(db, item.account, actor.user_id, upload, actor.now)
    stmt = select(ImportRow).where(ImportRow.batch_id == batch.id).order_by(ImportRow.row_no)
    return list(db.scalars(stmt))


def _confirm(
    db: DbSession, household: Household, item: _File, actor: Actor, rows: list[ImportRow]
) -> None:
    """Label every row as the household would, and confirm the file."""
    parts: list[list[AllocationDraft]] = []
    for row, habit, line in zip(rows, item.habits, item.statement.lines, strict=True):
        parts.append(_parts(habit, line.amount_minor, household.child))
        _done(edit_row(db, row.id, ProposalEdit(allocations=parts[-1])).status, 200)
    db.flush()
    chosen = [ConfirmItem(row_id=row.id, proposal_hash=_digest(row)) for row in rows]
    body = BulkConfirm(items=chosen, attestation=_attest(db, parts))
    _done(confirm_many(db, body, actor.user_id, actor.now).status, 200)


def _digest(row: ImportRow) -> str:
    """Return the hash of the proposal that a row holds."""
    return (row.proposal_hash or b"").hex()


def _parts(habit: Habit, amount: int, child: UUID) -> list[AllocationDraft]:
    """Label an amount, and give half of it to another scope when the habit says so.

    Returns:
        The parts.
    """
    shares = [(habit.label.scope, amount)]
    if habit.label.half is not None:
        other = int(amount / 2)
        shares = [(habit.label.scope, amount - other), (habit.label.half, other)]
    return [
        AllocationDraft(
            scope_code=scope,
            category_code=habit.label.category,
            amount_minor=part,
            beneficiary_id=child if habit.label.child else None,
            tags=[habit.label.tag] if habit.label.tag else [],
            source=AllocationSource.MANUAL,
        )
        for scope, part in shares
    ]


def _attest(db: DbSession, lines: list[list[AllocationDraft]]) -> Attestation:
    """Add up what is confirmed, as the dialog of the client does.

    Returns:
        The attestation.
    """
    counts: Counter[str] = Counter()
    totals: Counter[str] = Counter()
    for line in lines:
        counts.update({part.scope_code for part in line})
        for part in line:
            totals[part.scope_code] += part.amount_minor
    scopes = db.scalars(select(Scope).where(Scope.code.in_(counts)))
    return Attestation(
        by_scope=[
            ScopeAttestation(
                scope_id=scope.id, count=counts[scope.code], total_minor=totals[scope.code]
            )
            for scope in scopes
        ],
        total_count=len(lines),
        total_minor=sum(totals.values()),
    )


def _cash(db: DbSession, household: Household, month: Month, actor: Actor) -> None:
    """Register one purchase in cash."""
    day = month.first.replace(day=25)
    habit = Habit(25, "FEIRA SEMANAL", -1500 - 10 * month.index, 0, Label("joint", "alimentacao"))
    body = ManualEntry(
        account_id=household.cash.id,
        booking_date=day,
        value_date=day,
        description=habit.text,
        txn_type=TxnType.PURCHASE,
        amount_minor=habit.cents,
        currency="EUR",
        allocations=_parts(habit, habit.cents, household.child),
    )
    _done(manual_entry(db, body, actor.user_id, actor.now).status, 201)


def _rule(db: DbSession, actor: Actor) -> None:
    """Add one rule, so the rule pages have something to show."""
    body = RuleBody(
        name="Mercado Azul é alimentação",
        match={"all": [{"field": "merchant", "op": "equals", "value": "MERCADO AZUL"}]},
        action={"type": "classify", "scope_code": "joint", "category_code": "alimentacao"},
    )
    _done(create_rule(db, actor, body).status, 201)


def _done(status: int, wanted: int) -> None:
    """Stop when the product refuses a synthetic line.

    Raises:
        Refused: The step was refused.
    """
    if status != wanted:
        raise Refused(UNEXPECTED, "demo_refused")
