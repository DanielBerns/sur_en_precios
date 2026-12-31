"""Record how prices were selected and how many were carried forward.

Existing rows keep NULL: they predate the recorded method.

Revision ID: 0003_price_method
Revises: 0002_slot_items
Create Date: 2026-12-31 18:30:00

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003_price_method"
down_revision: Union[str, Sequence[str], None] = "0002_slot_items"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "evolution_daily_summaries"


def upgrade() -> None:
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns(_TABLE)}
    for column in (
        sa.Column("price_method", sa.String(length=16), nullable=True),
        sa.Column("prices_count", sa.Integer(), nullable=True),
        sa.Column("carried_prices_count", sa.Integer(), nullable=True),
    ):
        if column.name not in existing:
            op.add_column(_TABLE, column)


def downgrade() -> None:
    with op.batch_alter_table(_TABLE) as batch_op:
        batch_op.drop_column("carried_prices_count")
        batch_op.drop_column("prices_count")
        batch_op.drop_column("price_method")
