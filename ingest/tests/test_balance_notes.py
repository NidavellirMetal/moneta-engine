"""The running balance is compared in the order the file runs."""

from datetime import date

from moneta_contracts.statements import ParsedLine
from moneta_ingest.balances import balance_notes, has_balances


def _line(row_no: int, day: int, amount: int, balance: int | None) -> ParsedLine:
    """One synthetic movement."""
    when = date(2024, 3, day)
    return ParsedLine(
        row_no=row_no,
        booking_date=when,
        value_date=when,
        description="COMPRA LOJA TESTE",
        amount_minor=amount,
        currency="EUR",
        balance_after_minor=balance,
    )


def test_a_file_that_lists_the_newest_line_first_balances() -> None:
    """Many banks export newest first."""
    lines = [_line(1, 5, -200, 8800), _line(2, 4, -1000, 9000), _line(3, 2, 500, 10000)]
    assert balance_notes(lines) == []
    broken = [lines[0], _line(2, 4, -1000, 9100), lines[2]]
    assert [note.row for note in balance_notes(broken)] == [2, 1]


def test_only_two_neighbours_with_a_balance_can_be_compared() -> None:
    """One line, no balance column, and gaps give nothing to compare."""
    assert not has_balances([_line(1, 1, -1, 10)])
    assert not has_balances([_line(1, 1, -1, None), _line(2, 2, -1, None)])
    assert not has_balances([_line(1, 1, -1, 10), _line(2, 2, -1, None), _line(3, 3, -1, 8)])
    assert has_balances([_line(1, 1, -1, 10), _line(2, 2, -1, 9)])
