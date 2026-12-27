"""Index the inbox of every status in list order, without blocking writes.

The index of the pending rows cannot serve a list that has no status filter. It is dropped if it
exists and then built concurrently, so a run that stopped in the middle can run again.

Revision ID: b8c9d0e1f2a3
Revises: a7b8c9d0e1f2
Create Date: 2026-12-27 03:00:00.000000
"""

from collections.abc import Sequence

from alembic import op
from sqlalchemy import text

revision: str = "b8c9d0e1f2a3"
down_revision: str | None = "a7b8c9d0e1f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NAME = "ix_import_row_value_date_id"
_TABLE = "import_row"


def upgrade() -> None:
    """Build the index."""
    with op.get_context().autocommit_block():
        op.execute("SET lock_timeout = '5s'")
        _drop()
        op.create_index(
            _NAME,
            _TABLE,
            [text("value_date DESC"), text("id DESC")],
            postgresql_concurrently=True,
        )
        op.execute("RESET lock_timeout")


def downgrade() -> None:
    """Drop the index."""
    with op.get_context().autocommit_block():
        op.execute("SET lock_timeout = '5s'")
        _drop()
        op.execute("RESET lock_timeout")


def _drop() -> None:
    """Drop the index if it is there."""
    op.drop_index(_NAME, table_name=_TABLE, if_exists=True, postgresql_concurrently=True)
