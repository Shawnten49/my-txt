"""add scraper strategy metadata

Revision ID: d7b3c2a1e9f0
Revises: c4e8a1b2d3f4
Create Date: 2026-11-23 14:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d7b3c2a1e9f0"
down_revision: Union[str, None] = "c4e8a1b2d3f4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("download_main") as batch_op:
        batch_op.add_column(
            sa.Column("source_adapter", sa.String(length=50), nullable=True)
        )
        batch_op.add_column(
            sa.Column("parser_version", sa.String(length=20), nullable=True)
        )
        batch_op.add_column(
            sa.Column("entry_kind", sa.String(length=50), nullable=True)
        )
        batch_op.create_index(
            "ix_download_main_source_adapter",
            ["source_adapter"],
            unique=False,
        )

    with op.batch_alter_table("download_item") as batch_op:
        batch_op.add_column(
            sa.Column("source_adapter", sa.String(length=50), nullable=True)
        )
        batch_op.add_column(
            sa.Column("item_published_at", sa.DateTime(), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("download_item") as batch_op:
        batch_op.drop_column("item_published_at")
        batch_op.drop_column("source_adapter")

    with op.batch_alter_table("download_main") as batch_op:
        batch_op.drop_index("ix_download_main_source_adapter")
        batch_op.drop_column("entry_kind")
        batch_op.drop_column("parser_version")
        batch_op.drop_column("source_adapter")

