"""A cashback programme with entries for tests. Synthetic data only."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from uuid import uuid4

from sqlalchemy import delete

from moneta.models import CashbackEntry, CashbackProgram
from pipeline_support import session


@contextmanager
def programme_with_entries() -> Iterator[tuple[str, str]]:
    """Store a programme with an entry in February and one in March, and remove it afterwards.

    Yields:
        The programme code and id.
    """
    code = f"p{uuid4().hex[:8]}"
    with session() as db:
        found = CashbackProgram(
            code=code, name="Programa inventado", active=True, default_rate_bp=300
        )
        db.add(found)
        db.flush()
        for month in (2, 3):
            db.add(
                CashbackEntry(
                    program_id=found.id,
                    entry_date=date(2024, month, 1),
                    merchant="LOJA TESTE",
                    base_minor=1000,
                    cashback_minor=10 * month,
                    source="legacy",
                )
            )
        db.commit()
        program_id = str(found.id)
    try:
        yield code, program_id
    finally:
        forget_programmes(program_id)


def forget_programmes(*program_ids: str) -> None:
    """Remove these programmes and their entries."""
    with session() as db:
        db.execute(delete(CashbackEntry).where(CashbackEntry.program_id.in_(program_ids)))
        db.execute(delete(CashbackProgram).where(CashbackProgram.id.in_(program_ids)))
        db.commit()
