"""remove foreign keys and add download tables

Revision ID: c4e8a1b2d3f4
Revises: b7410f2dd29b
Create Date: 2026-11-23 10:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c4e8a1b2d3f4"
down_revision: Union[str, None] = "b7410f2dd29b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("PRAGMA foreign_keys=OFF")

    op.create_table(
        "book__without_fk",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("display_name", sa.String(length=255), nullable=False),
        sa.Column(
            "author_id", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column("source_key", sa.String(length=255), nullable=True),
        sa.Column("source_url", sa.String(length=1000), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("cover_path", sa.String(length=255), nullable=True),
        sa.Column(
            "serial_status",
            sa.String(length=20),
            server_default="unknown",
            nullable=False,
        ),
        sa.Column(
            "chapter_count", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column(
            "word_count", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source_key"),
    )
    op.execute(
        """
        INSERT INTO book__without_fk (
            id, name, display_name, author_id, source_key, source_url,
            description, cover_path, serial_status, chapter_count,
            word_count, created_at, updated_at
        )
        SELECT
            id, name, display_name, author_id, source_key, NULL,
            description, cover_path, serial_status, chapter_count,
            word_count, created_at, updated_at
        FROM book
        """
    )
    op.drop_table("book")
    op.rename_table("book__without_fk", "book")
    op.create_index("ix_book_author_id", "book", ["author_id"], unique=False)
    op.create_index("ix_book_source_url", "book", ["source_url"], unique=False)
    op.create_index(
        "ix_book_updated_id", "book", ["updated_at", "id"], unique=False
    )

    op.create_table(
        "book_item__without_fk",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("book_id", sa.Integer(), nullable=False),
        sa.Column("seq_no", sa.Integer(), nullable=False),
        sa.Column("chapter_name", sa.String(length=255), nullable=False),
        sa.Column("content_path", sa.String(length=500), nullable=False),
        sa.Column("item_source_url", sa.String(length=1000), nullable=True),
        sa.Column(
            "content_status",
            sa.String(length=20),
            server_default="active",
            nullable=False,
        ),
        sa.Column(
            "content_size_bytes",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
        sa.Column("content_sha256", sa.String(length=64), nullable=True),
        sa.Column(
            "word_count", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "book_id", "seq_no", name="uq_book_item_book_seq"
        ),
    )
    op.execute(
        """
        INSERT INTO book_item__without_fk (
            id, book_id, seq_no, chapter_name, content_path,
            item_source_url, content_status, content_size_bytes,
            content_sha256, word_count, created_at, updated_at
        )
        SELECT
            id, book_id, seq_no, chapter_name, content_path,
            NULL, content_status, content_size_bytes,
            content_sha256, word_count, created_at, updated_at
        FROM book_item
        """
    )
    op.drop_table("book_item")
    op.rename_table("book_item__without_fk", "book_item")
    op.create_index(
        "ix_book_item_book_id", "book_item", ["book_id"], unique=False
    )
    op.create_index(
        "ix_book_item_item_source_url",
        "book_item",
        ["item_source_url"],
        unique=False,
    )
    op.create_index(
        "ix_book_item_book_seq_id",
        "book_item",
        ["book_id", "seq_no", "id"],
        unique=False,
    )

    op.create_table(
        "book_category__without_fk",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("book_id", sa.Integer(), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "book_id", "category_id", name="uq_book_category_pair"
        ),
    )
    op.execute(
        """
        INSERT INTO book_category__without_fk (
            id, book_id, category_id, created_at
        )
        SELECT id, book_id, category_id, created_at
        FROM book_category
        """
    )
    op.drop_table("book_category")
    op.rename_table("book_category__without_fk", "book_category")
    op.create_index(
        "ix_book_category_category_book",
        "book_category",
        ["category_id", "book_id"],
        unique=False,
    )

    op.create_table(
        "download_main",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("batch_id", sa.String(length=64), nullable=False),
        sa.Column("analysis_id", sa.String(length=64), nullable=True),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("url", sa.String(length=1000), nullable=False),
        sa.Column(
            "chapter_count", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column(
            "processed_count", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column(
            "success_count", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column(
            "failed_count", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column(
            "download_progress", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column("msg", sa.Text(), server_default="", nullable=False),
        sa.Column("book_id", sa.Integer(), nullable=True),
        sa.Column("worker_id", sa.String(length=100), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "chapter_count >= 0", name="ck_download_main_count"
        ),
        sa.CheckConstraint(
            "download_progress IN (0, 1, 2, 3, 4, 5)",
            name="ck_download_main_progress",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("analysis_id"),
        sa.UniqueConstraint("batch_id"),
    )
    op.create_index(
        "ix_download_main_analysis_id",
        "download_main",
        ["analysis_id"],
        unique=False,
    )
    op.create_index(
        "ix_download_main_book_id", "download_main", ["book_id"], unique=False
    )
    op.create_index(
        "ix_download_main_created_id",
        "download_main",
        ["created_at", "id"],
        unique=False,
    )
    op.create_index(
        "ix_download_main_progress_id",
        "download_main",
        ["download_progress", "id"],
        unique=False,
    )
    op.create_index(
        "ix_download_main_title", "download_main", ["title"], unique=False
    )
    op.create_index(
        "ix_download_main_url", "download_main", ["url"], unique=False
    )

    op.create_table(
        "download_item",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("batch_id", sa.String(length=64), nullable=False),
        sa.Column("main_id", sa.Integer(), nullable=False),
        sa.Column("item_id", sa.String(length=128), nullable=False),
        sa.Column("item_no", sa.String(length=128), nullable=False),
        sa.Column("item_name", sa.String(length=255), nullable=True),
        sa.Column("volume_name", sa.String(length=255), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("content_url", sa.String(length=1000), nullable=False),
        sa.Column(
            "download_progress", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column("msg", sa.Text(), server_default="", nullable=False),
        sa.Column("content_path", sa.String(length=500), nullable=True),
        sa.Column("book_item_id", sa.Integer(), nullable=True),
        sa.Column(
            "attempt_count", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "download_progress IN (0, 1, 2, 3)",
            name="ck_download_item_progress",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "main_id", "item_id", name="uq_download_item_main_item"
        ),
    )
    op.create_index(
        "ix_download_item_batch_id",
        "download_item",
        ["batch_id"],
        unique=False,
    )
    op.create_index(
        "ix_download_item_book_item_id",
        "download_item",
        ["book_item_id"],
        unique=False,
    )
    op.create_index(
        "ix_download_item_main_id",
        "download_item",
        ["main_id"],
        unique=False,
    )
    op.create_index(
        "ix_download_item_main_progress_order",
        "download_item",
        ["main_id", "download_progress", "sort_order"],
        unique=False,
    )


def downgrade() -> None:
    op.execute("PRAGMA foreign_keys=OFF")
    op.drop_table("download_item")
    op.drop_table("download_main")

    op.create_table(
        "book_category__restore",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("book_id", sa.Integer(), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["book_id"], ["book.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["category_id"], ["category.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "book_id", "category_id", name="uq_book_category_pair"
        ),
    )
    op.execute(
        """
        INSERT INTO book_category__restore (id, book_id, category_id, created_at)
        SELECT id, book_id, category_id, created_at FROM book_category
        """
    )
    op.drop_table("book_category")
    op.rename_table("book_category__restore", "book_category")
    op.create_index(
        "ix_book_category_category_book",
        "book_category",
        ["category_id", "book_id"],
        unique=False,
    )

    op.create_table(
        "book_item__restore",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("book_id", sa.Integer(), nullable=False),
        sa.Column("seq_no", sa.Integer(), nullable=False),
        sa.Column("chapter_name", sa.String(length=255), nullable=False),
        sa.Column("content_path", sa.String(length=500), nullable=False),
        sa.Column(
            "content_status",
            sa.String(length=20),
            server_default="active",
            nullable=False,
        ),
        sa.Column(
            "content_size_bytes",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
        sa.Column("content_sha256", sa.String(length=64), nullable=True),
        sa.Column(
            "word_count", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["book_id"], ["book.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "book_id", "seq_no", name="uq_book_item_book_seq"
        ),
    )
    op.execute(
        """
        INSERT INTO book_item__restore (
            id, book_id, seq_no, chapter_name, content_path, content_status,
            content_size_bytes, content_sha256, word_count, created_at, updated_at
        )
        SELECT
            id, book_id, seq_no, chapter_name, content_path, content_status,
            content_size_bytes, content_sha256, word_count, created_at, updated_at
        FROM book_item
        """
    )
    op.drop_table("book_item")
    op.rename_table("book_item__restore", "book_item")
    op.create_index(
        "ix_book_item_book_seq_id",
        "book_item",
        ["book_id", "seq_no", "id"],
        unique=False,
    )

    op.create_table(
        "book__restore",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("display_name", sa.String(length=255), nullable=False),
        sa.Column(
            "author_id", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column("source_key", sa.String(length=255), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("cover_path", sa.String(length=255), nullable=True),
        sa.Column(
            "serial_status",
            sa.String(length=20),
            server_default="unknown",
            nullable=False,
        ),
        sa.Column(
            "chapter_count", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column(
            "word_count", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["author_id"], ["author.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source_key"),
    )
    op.execute(
        """
        INSERT INTO book__restore (
            id, name, display_name, author_id, source_key, description,
            cover_path, serial_status, chapter_count, word_count,
            created_at, updated_at
        )
        SELECT
            id, name, display_name, author_id, source_key, description,
            cover_path, serial_status, chapter_count, word_count,
            created_at, updated_at
        FROM book
        """
    )
    op.drop_table("book")
    op.rename_table("book__restore", "book")
    op.create_index(
        "ix_book_updated_id", "book", ["updated_at", "id"], unique=False
    )
