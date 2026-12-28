"""Propose card-settlement links. The debit is not registered here."""

from collections.abc import Sequence

from moneta_classify.link_model import (
    LinkLine,
    Reconciliation,
    SettlementProposal,
    StatementView,
)
from moneta_classify.link_ratio import near
from moneta_contracts.enums import CategoryKind, TxnType

_CATEGORY = "cartao_credito"
_WINDOW = 5


def propose_settlements(
    lines: Sequence[LinkLine],
    statements: Sequence[StatementView],
    settlement_merchants: frozenset[str],
) -> list[SettlementProposal]:
    """Match card-settlement debits to statements. Each statement is used once.

    A statement that names a card explains only the debit of that card. Until a card has a
    debit name, a direct debit of exactly its statement's amount, when due, is proposed for it.
    Equal amounts are matched for every debit before a different amount takes a statement.

    Returns:
        One proposal per matching debit, earliest first.
    """
    debits = _debits(list(enumerate(lines)), statements, settlement_merchants)
    taken: set[str] = set()
    exact = {index: _exact(line, statements, taken) for index, line in debits}
    found: list[SettlementProposal] = []
    for index, line in debits:
        proposal = exact[index]
        if proposal is None and line.key.merchant_key in settlement_merchants:
            proposal = _nearest(line, statements, taken)
        if proposal is not None:
            found.append(proposal)
    return found


def _debits(
    rows: Sequence[tuple[int, LinkLine]],
    statements: Sequence[StatementView],
    merchants: frozenset[str],
) -> list[tuple[int, LinkLine]]:
    """Return the debits that may settle a card, earliest first.

    Returns:
        The matching rows.
    """
    chosen = [(index, line) for index, line in rows if _is_settlement(line, statements, merchants)]
    return sorted(chosen, key=lambda item: (item[1].value_date, item[0]))


def _is_settlement(
    line: LinkLine,
    statements: Sequence[StatementView],
    merchants: frozenset[str],
) -> bool:
    """Return whether a line may be the settlement debit of a card.

    Returns:
        True for a direct debit under a card's name, or of exactly the amount of a due
        statement whose card has none yet.
    """
    if line.txn_type is not TxnType.DIRECT_DEBIT:
        return False
    if line.key.merchant_key in merchants:
        return True
    return any(
        item.merchant_key is None
        and item.amount_debited_minor == abs(line.amount_minor)
        and near(item.due_date, line.value_date, _WINDOW)
        for item in statements
    )


def _exact(
    line: LinkLine,
    statements: Sequence[StatementView],
    taken: set[str],
) -> SettlementProposal | None:
    """Match one debit to a statement of exactly its amount.

    Returns:
        The match with the closest due date, or None.
    """
    window = [
        item
        for item in statements
        if item.merchant_key in (None, line.key.merchant_key)
        and item.amount_debited_minor == abs(line.amount_minor)
        and _open(item, line, taken)
    ]
    if not window:
        return None
    chosen = min(window, key=lambda item: (_gap(item, line), item.statement_id))
    taken.add(chosen.statement_id)
    return _status(line, chosen.statement_id, Reconciliation.RECONCILED, 0)


def _nearest(
    line: LinkLine,
    statements: Sequence[StatementView],
    taken: set[str],
) -> SettlementProposal:
    """Match the debit of a known card to the nearest amount among that card's statements.

    A card without a debit name is left out, because the debit can be another card's.

    Returns:
        A mismatch, or a missing statement.
    """
    window = [
        item
        for item in statements
        if item.merchant_key == line.key.merchant_key and _open(item, line, taken)
    ]
    if not window:
        return _status(line, None, Reconciliation.MISSING_STATEMENT, None)
    chosen = min(window, key=lambda item: (_amount_gap(item, line), item.statement_id))
    taken.add(chosen.statement_id)
    difference = chosen.amount_debited_minor - abs(line.amount_minor)
    return _status(line, chosen.statement_id, Reconciliation.AMOUNT_MISMATCH, difference)


def _open(item: StatementView, line: LinkLine, taken: set[str]) -> bool:
    """Return whether a statement is unused and due near the debit.

    Returns:
        True when the statement can still explain the debit.
    """
    return item.statement_id not in taken and near(item.due_date, line.value_date, _WINDOW)


def _gap(item: StatementView, line: LinkLine) -> int:
    """Return the days between a due date and the debit.

    Returns:
        The absolute day gap.
    """
    return abs((item.due_date - line.value_date).days)


def _amount_gap(item: StatementView, line: LinkLine) -> int:
    """Return how far a statement debit is from the bank debit.

    Returns:
        The absolute difference in minor units.
    """
    return abs(item.amount_debited_minor - abs(line.amount_minor))


def _status(
    line: LinkLine,
    statement_id: str | None,
    status: Reconciliation,
    difference: int | None,
) -> SettlementProposal:
    """Build the settlement proposal.

    Returns:
        The proposal. It does not register the debit.
    """
    return SettlementProposal(
        line.line_id,
        statement_id,
        status,
        difference,
        _CATEGORY,
        CategoryKind.SETTLEMENT,
    )
