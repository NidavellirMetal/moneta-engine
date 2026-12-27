"""Registered purchases, statements, and card debit names that the linkers may read."""

from collections.abc import Collection, Mapping, Sequence
from datetime import date, timedelta
from math import ceil, floor
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    ColumnElement,
    Date,
    Numeric,
    Select,
    Text,
    Uuid,
    cast,
    func,
    or_,
    select,
    true,
)
from sqlalchemy.orm import Session as DbSession
from sqlalchemy.sql.selectable import TableValuedAlias

from moneta.models import Account, Statement, Txn, TxnLink
from moneta.pipeline.labels import Label, parts_of_lines
from moneta.pipeline.subjects import Subject
from moneta.rules.facts import link_line
from moneta.tables import Column, table_of
from moneta_classify.link_fx import FEE_BAND
from moneta_classify.link_model import FxTrace, LinkLine, ParentPart, StatementView
from moneta_classify.pipeline_types import LinkContext
from moneta_contracts.enums import TxnType

_REFUND_DAYS = timedelta(days=120)
_DAY = timedelta(days=1)
_PER_FEE = 10
_DUE_DAYS = timedelta(days=5)
_STATEMENTS = 50
_PURCHASE = TxnType.PURCHASE.value


def link_context(
    db: DbSession,
    subjects: Sequence[Subject],
    held: Mapping[str, Sequence[ParentPart]],
) -> tuple[LinkContext, frozenset[str]]:
    """Gather what the linkers need for these lines.

    Args:
        db: The session.
        subjects: The lines to label. A known duplicate takes the parts of its registered line.
        held: Parts that are already decided for some lines of the batch.

    Returns:
        The context, and the merchants whose purchases have carried a conversion fee. Only
        registered purchases are candidates.
    """
    found = [*_refundable(db, subjects), *_hosts(db, subjects)]
    keys = {item.link.key.merchant_key for item in subjects}
    prior = _prior_fx(db, keys | {txn.merchant_key for txn in found})
    candidates = {str(txn.id): _line(txn, prior) for txn in found}
    known = {item.txn_id: item.link.line_id for item in subjects if item.txn_id is not None}
    ids = {txn.id: str(txn.id) for txn in found} | known
    parts = {ids[key]: _parents(labels) for key, labels in parts_of_lines(db, ids).items()}
    context = LinkContext(
        _statements(db, subjects),
        _settlement_merchants(db),
        parts | dict(held),
        tuple(candidates.values()),
    )
    return context, prior


def _prior_fx(db: DbSession, keys: Collection[str]) -> frozenset[str]:
    """Name the merchants among these that have carried a conversion fee.

    Returns:
        Their keys.
    """
    stmt = (
        select(Txn.merchant_key)
        .join(TxnLink, TxnLink.to_txn_id == Txn.id)
        .where(TxnLink.link_type == "fx_fee", Txn.merchant_key.in_(keys))
        .distinct()
    )
    return frozenset(db.scalars(stmt))


def _of_type(subjects: Sequence[Subject], kind: TxnType) -> list[Subject]:
    """Keep the subjects of one transaction type.

    Returns:
        Them.
    """
    return [item for item in subjects if item.link.txn_type is kind]


def _refundable(db: DbSession, subjects: Sequence[Subject]) -> Sequence[Txn]:
    """Read, for each refund, the newest purchase of its merchant that can take it.

    The purchase is at most 120 days older and not smaller than the refund. A file of
    several years therefore keeps the purchase of an early refund.

    Returns:
        At most one purchase for each refund.
    """
    refunds = _of_type(subjects, TxnType.REFUND)
    if not refunds:
        return ()
    wanted = _refunds(refunds)
    newest = (
        select(Txn.id)
        .where(
            Txn.txn_type == _PURCHASE,
            Txn.merchant_key == wanted.c.merchant,
            Txn.value_date.between(wanted.c.first, wanted.c.day),
            func.abs(Txn.amount_minor) >= wanted.c.amount,
        )
        .order_by(Txn.value_date.desc(), Txn.id.desc())
        .limit(1)
        .lateral("newest")
    )
    found = select(newest.c.id).select_from(wanted).join(newest, true())
    return db.scalars(_ordered(select(Txn).where(Txn.id.in_(found)))).all()


def _refunds(refunds: Sequence[Subject]) -> TableValuedAlias:
    """Pass the refunds to the database as one table.

    Returns:
        The table: merchant, amount, and the first and last day of a purchase.
    """
    links = [item.link for item in refunds]
    columns: tuple[Column, ...] = (
        ("merchant", Text, [link.key.merchant_key for link in links]),
        ("amount", BigInteger, [abs(link.amount_minor) for link in links]),
        ("first", Date, [link.value_date - _REFUND_DAYS for link in links]),
        ("day", Date, [link.value_date for link in links]),
    )
    return table_of(columns, "refunds")


def _hosts(db: DbSession, subjects: Sequence[Subject]) -> Sequence[Txn]:
    """Read, for each conversion fee, the purchases that can take it.

    Such a purchase is on the same account, within a day, of an amount the fee is a likely
    share of, and without a fee. Each fee reads its own, so a file of several years keeps
    the purchase of an early fee.

    Returns:
        At most 10 purchases for each fee, the likeliest first.
    """
    fees = _of_type(subjects, TxnType.FX_FEE)
    if not fees:
        return ()
    wanted = _fee_table(fees)
    linked = select(TxnLink.to_txn_id).where(TxnLink.link_type == "fx_fee")
    abroad = or_(Txn.original_currency.is_not(None), Txn.merchant_key.in_(_charged()))
    share = cast(wanted.c.fee, Numeric) / func.nullif(func.abs(Txn.amount_minor), 0)
    likeliest = (
        select(Txn.id)
        .where(
            Txn.txn_type == _PURCHASE,
            Txn.account_id == wanted.c.account,
            Txn.value_date.between(wanted.c.first, wanted.c.last),
            func.abs(Txn.amount_minor).between(wanted.c.low, wanted.c.high),
            abroad,
            Txn.id.not_in(linked),
        )
        .order_by(func.abs(share - float(FEE_BAND.target)), Txn.value_date, Txn.id.desc())
        .limit(_PER_FEE)
        .lateral("likeliest")
    )
    found = select(likeliest.c.id).select_from(wanted).join(likeliest, true())
    return db.scalars(_ordered(select(Txn).where(Txn.id.in_(found)))).all()


def _charged() -> Select[str]:
    """Select the merchants whose purchases have carried a conversion fee.

    Returns:
        The query of their keys.
    """
    return (
        select(Txn.merchant_key)
        .join(TxnLink, TxnLink.to_txn_id == Txn.id)
        .where(TxnLink.link_type == "fx_fee")
    )


def _fee_table(fees: Sequence[Subject]) -> TableValuedAlias:
    """Pass the fees to the database as one table.

    Returns:
        The table: account, fee, the first and last day of a purchase, and the smallest and
        largest purchase the fee can belong to.
    """
    links = [item.link for item in fees]
    sizes = [abs(link.amount_minor) for link in links]
    most = FEE_BAND.target + FEE_BAND.tolerance
    least = FEE_BAND.target - FEE_BAND.tolerance
    columns: tuple[Column, ...] = (
        ("account", Uuid, [UUID(item.owner.account_id) for item in fees]),
        ("fee", BigInteger, sizes),
        ("first", Date, [link.value_date - _DAY for link in links]),
        ("last", Date, [link.value_date + _DAY for link in links]),
        ("low", BigInteger, [ceil(size / most) for size in sizes]),
        ("high", BigInteger, [floor(size / least) for size in sizes]),
    )
    return table_of(columns, "fees")


def _ordered(stmt: Select[Txn]) -> Select[Txn]:
    """Put the newest lines first, so that a tie is decided the same way every time.

    Returns:
        The query.
    """
    return stmt.order_by(Txn.value_date.desc(), Txn.id.desc())


def _line(txn: Txn, prior: Collection[str]) -> LinkLine:
    """Describe a registered purchase.

    Returns:
        The line a linker can choose as a parent.
    """
    return link_line(txn, FxTrace(txn.original_currency, txn.merchant_key in prior))


def _parents(labels: list[Label]) -> tuple[ParentPart, ...]:
    """Copy confirmed parts into the shape a child inherits.

    Returns:
        The parent parts.
    """
    return tuple(
        ParentPart(
            item.scope_code,
            item.category_code,
            item.amount_minor,
            item.confidence,
            item.subcategory_code,
        )
        for item in labels
    )


def _statements(db: DbSession, subjects: Sequence[Subject]) -> tuple[StatementView, ...]:
    """Read the unsettled statements that fall due near a direct debit.

    Returns:
        At most 50, each with the debit name of its card.
    """
    days = [item.link.value_date for item in _of_type(subjects, TxnType.DIRECT_DEBIT)]
    if not days:
        return ()
    stmt = (
        select(Statement, Account.settlement_merchant_key)
        .join(Account, Account.id == Statement.account_id)
        .where(Statement.settlement_txn_id.is_(None), _due(min(days), max(days)))
        .order_by(Statement.due_date.desc(), Statement.id)
        .limit(_STATEMENTS)
    )
    return tuple(
        StatementView(str(row.id), row.amount_debited_minor, row.due_date, merchant)
        for row, merchant in db.execute(stmt)
        if row.due_date is not None
    )


def _due(first: date, last: date) -> ColumnElement[bool]:
    """Match a due date within five days of the debits.

    Returns:
        The condition.
    """
    return Statement.due_date.between(first - _DUE_DAYS, last + _DUE_DAYS)


def _settlement_merchants(db: DbSession) -> frozenset[str]:
    """Read the debit names of the card accounts.

    Returns:
        Them.
    """
    stmt = select(Account.settlement_merchant_key).where(
        Account.kind == "credit_card",
        Account.settlement_merchant_key.is_not(None),
    )
    return frozenset(name for name in db.scalars(stmt) if name is not None)
