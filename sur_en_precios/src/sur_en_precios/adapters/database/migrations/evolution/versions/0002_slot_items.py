"""Add item_kind and slot_id columns to evolution_daily_items for hybrid baskets.

Revision ID: 0002_slot_items
Revises: 0001_initial
Create Date: 2026-12-08 16:45:00

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002_slot_items"
down_revision: Union[str, Sequence[str], None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_cols = {
        col["name"] for col in inspector.get_columns("evolution_daily_items")
    }
    if "item_kind" not in existing_cols:
        op.add_column(
            "evolution_daily_items",
            sa.Column(
                "item_kind",
                sa.String(length=16),
                nullable=True,
                server_default="ean",
            ),
        )
    if "slot_id" not in existing_cols:
        op.add_column(
            "evolution_daily_items",
            sa.Column("slot_id", sa.String(length=64), nullable=True),
        )


def downgrade() -> None:
    with op.batch_alter_table("evolution_daily_items") as batch_op:
        batch_op.drop_column("slot_id")
        batch_op.drop_column("item_kind")
