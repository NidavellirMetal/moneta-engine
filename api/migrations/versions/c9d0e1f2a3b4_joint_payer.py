"""Mark the adult who pays the joint bills.

The settlement took the two adults in the order of their random ids, so it could take the wrong one
for the payer. Nobody has the mark after this revision, because the database does not know who pays.
The settlement stays empty until a person sets it.

Revision ID: c9d0e1f2a3b4
Revises: b8c9d0e1f2a3
Create Date: 2026-12-29 14:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c9d0e1f2a3b4"
down_revision: str | None = "b8c9d0e1f2a3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NAME = "uq_household_member_pays_joint"
_TABLE = "household_member"


def upgrade() -> None:
    """Add the mark, and let at most one member have it."""
    with op.get_context().autocommit_block():
        op.execute("SET lock_timeout = '5s'")
        op.add_column(
            _TABLE,
            sa.Column("pays_joint", sa.Boolean(), nullable=False, server_default="false"),
            if_not_exists=True,
        )
        op.drop_index(_NAME, table_name=_TABLE, if_exists=True, postgresql_concurrently=True)
        op.create_index(
            _NAME,
            _TABLE,
            ["pays_joint"],
            unique=True,
            postgresql_where=sa.text("pays_joint"),
            postgresql_concurrently=True,
        )
        op.execute("RESET lock_timeout")


def downgrade() -> None:
    """Drop the mark."""
    with op.get_context().autocommit_block():
        op.execute("SET lock_timeout = '5s'")
        op.drop_index(_NAME, table_name=_TABLE, if_exists=True, postgresql_concurrently=True)
        op.drop_column(_TABLE, "pays_joint", if_exists=True)
        op.execute("RESET lock_timeout")
