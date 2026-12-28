"""Build one month of synthetic statements. The same day always gives the same lines."""

from calendar import monthrange
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from moneta.demo.habits import DEBIT, Habit, Label
from moneta_contracts.statements import CardStatementTotals, ParsedLine, ParsedStatement

_DUE = 5


@dataclass(frozen=True)
class Month:
    """One calendar month, and how many months of the demonstration came before it."""

    first: date
    index: int

    @property
    def last(self) -> date:
        """The last day of the month."""
        return self.first.replace(day=monthrange(self.first.year, self.first.month)[1])


def months_before(today: date, count: int) -> list[Month]:
    """List the complete months before a day, oldest first.

    Returns:
        The months.
    """
    first = today.replace(day=1)
    found: list[date] = []
    for _ in range(count):
        first = (first - timedelta(days=1)).replace(day=1)
        found.append(first)
    return [Month(day, index) for index, day in enumerate(reversed(found))]


def due(habits: Sequence[Habit], month: Month) -> list[Habit]:
    """Choose the habits that fall in a month, in order of their day.

    Returns:
        The habits.
    """
    chosen = [habit for habit in habits if month.index % habit.every == 0]
    return sorted(chosen, key=lambda habit: habit.day)


def bank(habits: Sequence[Habit], month: Month) -> ParsedStatement:
    """Write the bank export of a month.

    Returns:
        The statement.
    """
    return ParsedStatement(
        parser="synthetic",
        institution="Banco Teste",
        period_start=month.first,
        period_end=month.last,
        lines=_lines(habits, month),
    )


def card(habits: Sequence[Habit], month: Month) -> ParsedStatement:
    """Write the card statement of a month, which is debited in full in the next one.

    Returns:
        The statement.
    """
    lines = _lines(habits, month)
    spent = -sum(line.amount_minor for line in lines)
    return ParsedStatement(
        parser="synthetic",
        institution="Banco Teste",
        period_start=month.first,
        period_end=month.last,
        lines=lines,
        card_statement=CardStatementTotals(
            previous_balance_minor=0,
            purchases_minor=-spent,
            payments_minor=0,
            new_balance_minor=spent,
            amount_debited_minor=spent,
            statement_date=month.last,
            due_date=month.last + timedelta(days=_DUE),
        ),
    )


def card_debit(habits: Sequence[Habit], month: Month) -> Habit:
    """Name the debit that pays the card statement of a month.

    Returns:
        The line for the bank export of the next month.
    """
    total = sum(line.amount_minor for line in _lines(habits, month))
    return Habit(_DUE, DEBIT, total, 0, Label("joint", "cartao_credito"))


def _lines(habits: Sequence[Habit], month: Month) -> list[ParsedLine]:
    """Write the line of each habit.

    Returns:
        The lines, numbered from one.
    """
    return [
        ParsedLine(
            row_no=number,
            booking_date=month.first.replace(day=habit.day),
            value_date=month.first.replace(day=habit.day),
            description=habit.text,
            amount_minor=habit.cents + _shift(habit, month),
            currency="EUR",
        )
        for number, habit in enumerate(habits, start=1)
    ]


def _shift(habit: Habit, month: Month) -> int:
    """Move an amount within its spread, without a random source.

    Returns:
        The cents to add.
    """
    return (month.index * 7919 + habit.day * 104729) % (2 * habit.spread + 1) - habit.spread
