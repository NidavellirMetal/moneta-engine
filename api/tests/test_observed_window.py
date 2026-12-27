"""Past the scan cap the diagnostics keep the newest lines."""

from datetime import date

import pytest

from auth_support import database
from list_support import ledger
from moneta.jobs import observed as scan


def test_the_oldest_lines_are_the_ones_left_out(monkeypatch: pytest.MonkeyPatch) -> None:
    """The lines kept are the newest, still in date order."""
    with ledger() as book:
        for day in (2, 9, 4, 7):
            book.add(day)
        monkeypatch.setattr(scan, "_CAP", 3)
        with database() as db:
            found = scan.observed(db, date(2024, 5, 1))
        days = [item.line.value_date for item in found]
        assert days == [date(2024, 5, 5), date(2024, 5, 8), date(2024, 5, 10)]
