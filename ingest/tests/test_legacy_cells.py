"""Cell failures for the legacy reader. Every value is synthetic."""

from collections.abc import Callable
from datetime import date

import pytest

from moneta_contracts.legacy import LegacyAnomaly
from moneta_ingest.legacy_layout import CARTAO, CONTA, LEVANTAMENTO
from moneta_ingest.legacy_rows import (
    Cells,
    Skip,
    as_day,
    as_money,
    cartao_row,
    conta_row,
    levantamento_row,
)
from moneta_ingest.legacy_workbook import read
from moneta_ingest.synthetic_legacy import bank_row, card_row, cash_row, scope_edges


def test_an_amount_is_a_whole_number_of_cents() -> None:
    """Binary noise is dropped, and a bool or a longer fraction is refused."""
    assert as_money(True) is None
    assert as_money("") is None
    assert as_money(1.005) is None
    assert as_money(12.300000000000001) == 1230
    assert as_money("9.999,99") == 999999


def test_a_day_is_text_a_serial_or_a_date() -> None:
    """A bool, an overflow serial, and a blank cell are not days."""
    assert as_day(1e20) is None
    assert as_day(True) is None
    assert as_day("  ") is None
    assert as_day({}) is None
    assert as_day(date(2024, 1, 2)) == date(2024, 1, 2)
    assert as_day(45293) == date(2024, 1, 2)


@pytest.mark.parametrize(
    ("typed", "day"),
    [
        ("31-11-2015", date(2015, 11, 30)),
        ("29-02-2015", date(2015, 2, 28)),
        ("31-02-2016", date(2016, 2, 29)),
    ],
)
def test_a_day_that_its_month_does_not_have_moves_to_the_month_end(typed: str, day: date) -> None:
    """The line stays in its month, and a note names the row and the column."""
    cells = Cells("tbLevantamento", 3, cash_row(booking=typed), LEVANTAMENTO.titles)
    row = levantamento_row(cells)
    assert (row.booking_date, row.value_date) == (day, day)
    assert [(item.code, item.row, item.column) for item in cells.notes] == [
        ("moved_date", 3, "Data de Movimento")
    ]


@pytest.mark.parametrize("typed", ["32-01-2015", "00-01-2015", "31-13-2015", "31-02-1999", "3102"])
def test_a_day_that_is_wrong_in_another_way_is_still_refused(typed: str) -> None:
    """There is no closest day to choose for these."""
    cells = Cells("tbLevantamento", 3, cash_row(booking=typed), LEVANTAMENTO.titles)
    assert _refusal(levantamento_row, cells) == ("bad_date", "Data de Movimento")
    assert cells.notes == []


@pytest.mark.parametrize(
    ("cells", "code", "column"),
    [
        (bank_row("nope"), "bad_date", "Data Movimento"),
        (bank_row(value="01-01-1999"), "bad_date", "Data Valor"),
        (bank_row(description=""), "incomplete", "Descritivo"),
        (bank_row(description=None), "incomplete", "Descritivo"),
        (bank_row(amount=True), "bad_amount", "Montante"),
        (bank_row(scope=""), "incomplete", "Tipo Despesa"),
        (bank_row(category="A" * 81), "incomplete", "Despesas/Receitas"),
        (bank_row(detail="A" * 81), "incomplete", "Sub Categoria"),
    ],
)
def test_a_bank_row_names_the_first_bad_column(
    cells: tuple[object, ...], code: str, column: str
) -> None:
    """The refusal holds the code and the column, never the cell."""
    assert _refusal(conta_row, Cells("tbConta", 3, cells, CONTA.titles)) == (code, column)


@pytest.mark.parametrize(
    ("cells", "code", "column"),
    [
        (cash_row(booking="nope"), "bad_date", "Data de Movimento"),
        (cash_row(description=""), "incomplete", "Descritivo"),
        (cash_row(amount="nope"), "bad_amount", "Montante"),
        (cash_row(category="A" * 81), "incomplete", "Categoria"),
        (cash_row(category=None), "incomplete", "Categoria"),
        (cash_row(scope=""), "incomplete", "Tipo"),
    ],
)
def test_a_withdrawal_row_names_the_first_bad_column(
    cells: tuple[object, ...], code: str, column: str
) -> None:
    """The same holds for a withdrawal row."""
    row = Cells("tbLevantamento", 3, cells, LEVANTAMENTO.titles)
    assert _refusal(levantamento_row, row) == (code, column)


def test_a_card_row_needs_a_category() -> None:
    """A row without one would be left out, so it is refused and counted."""
    row = Cells("tbCartão", 3, card_row(category=None), CARTAO.titles)
    assert _refusal(cartao_row, row) == ("incomplete", "Categoria")


def test_a_card_row_may_have_no_settlement() -> None:
    """A blank settlement date is absent, and a bad one is refused."""
    assert cartao_row(Cells("tbCartão", 3, card_row(settled="  "), CARTAO.titles)).amount_minor > 0
    bad = Cells("tbCartão", 3, card_row(settled="nope"), CARTAO.titles)
    assert _refusal(cartao_row, bad) == ("bad_date", "Movimento Conta")


def test_scope_edges_keep_the_first_start_date() -> None:
    """A long label and a bad date are skipped, and a blank ends the list."""
    book = read(scope_edges())
    assert book.scopes == ["Conjunta", "Isolada - A"]
    assert book.start_date == date(2024, 1, 1)
    assert [item.code for item in book.anomalies] == ["incomplete", "bad_date"]
    assert "Depois" not in book.scopes
    assert "A" * 501 not in str(book.anomalies)


def _refusal(build: Callable[[Cells], object], cells: Cells) -> tuple[str, str]:
    """Return the code and column a row is refused with.

    Returns:
        The code and the column.

    Raises:
        AssertionError: The row was accepted.
    """
    try:
        build(cells)
    except Skip as skipped:
        anomaly: LegacyAnomaly = skipped.anomaly
        return anomaly.code, anomaly.column
    raise AssertionError("row")
