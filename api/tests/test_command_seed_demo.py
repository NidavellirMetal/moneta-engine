"""`seed-demo` fills an empty database, and only an empty one."""

import io
import sys
from datetime import date
from uuid import UUID

import pytest
from sqlalchemy import Select, create_engine, select
from sqlalchemy.orm import Session

from command_support import empty_database, fresh_database
from moneta.demo.habits import CARD
from moneta.demo.months import card, due, months_before
from moneta.entry import main
from moneta.models import AppUser, ImportBatch, ImportRow, Statement, Txn

__all__ = ["empty_database", "fresh_database"]

_PHRASE = "correct horse battery"


def _seed(monkeypatch: pytest.MonkeyPatch, *args: str) -> int:
    """Run the command with a password on standard input.

    Returns:
        The exit status.
    """
    monkeypatch.setattr(sys, "stdin", io.StringIO(f"{_PHRASE}\n"))
    return main(("seed-demo", *args))


def test_it_fills_an_empty_database_once(
    fresh_database: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A year is registered, a month waits, and a second run is refused and adds nothing."""
    codes = [_seed(monkeypatch, "--synthetic", name) for name in ("demo", "outra")]
    assert codes == [0, 4]
    said = capsys.readouterr()
    assert "database_not_empty" in said.err
    first, registered, second, waiting = said.out.split()
    assert (first, second) == ("registered", "waiting")
    lines, rows, files = _held(fresh_database)
    assert (lines, rows, files) == (int(registered), int(waiting), 3)
    assert min(lines // 10, rows) > 20


def _held(url: str) -> tuple[int, int, int]:
    """Check the user and the paid statements, and count the rest.

    Returns:
        The registered lines, the waiting rows, and the open files.
    """
    engine = create_engine(url)
    with Session(engine) as db:
        assert db.scalars(select(AppUser.username)).all() == ["demo"]
        paid = select(Statement.reconciled).order_by(Statement.period_start)
        assert db.scalars(paid).all() == [True] * 12 + [False] * 2
        found = (
            _count(db, select(Txn.id)),
            _count(db, select(ImportRow.id).where(ImportRow.status == "pending")),
            _count(db, select(ImportBatch.id).where(ImportBatch.status == "open")),
        )
    engine.dispose()
    return found


def _count(db: Session, stmt: Select[UUID]) -> int:
    """Count what a query finds.

    Returns:
        The number of rows.
    """
    return len(db.scalars(stmt).all())


@pytest.mark.parametrize("args", [(), ("demo",), ("--synthetic",), ("--synthetic", "a", "b")])
def test_it_needs_the_flag_and_one_name(
    args: tuple[str, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the flag nothing is opened, so a real database is never touched by mistake."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert _seed(monkeypatch, *args) == 2


def test_the_same_day_gives_the_same_lines() -> None:
    """No random source is used, and a statement adds up to its lines."""
    months = months_before(date(2026, 1, 15), 14)
    assert (months[0].first, months[-1].last) == (date(2024, 11, 1), date(2025, 12, 31))
    first, again = (card(due(CARD, months[4]), months[4]) for _ in range(2))
    assert first == again
    assert first.card_statement is not None
    assert first.card_statement.purchases_minor == -sum(line.amount_minor for line in first.lines)
