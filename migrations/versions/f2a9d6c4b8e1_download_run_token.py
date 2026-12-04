"""add download run token

Revision ID: f2a9d6c4b8e1
Revises: d7b3c2a1e9f0
Create Date: 2026-11-24 10:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f2a9d6c4b8e1"
down_revision: Union[str, None] = "d7b3c2a1e9f0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("download_main") as batch_op:
        batch_op.add_column(
            sa.Column("run_token", sa.String(length=64), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("download_main") as batch_op:
        batch_op.drop_column("run_token")

