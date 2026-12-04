from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import (
    CheckConstraint,
    Boolean,
    Column,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now, onupdate=utc_now
    )


book_category = Table(
    "book_category",
    Base.metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column(
        "book_id",
        Integer,
        nullable=False,
    ),
    Column(
        "category_id",
        Integer,
        nullable=False,
    ),
    Column("created_at", DateTime, nullable=False, default=utc_now),
    UniqueConstraint("book_id", "category_id", name="uq_book_category_pair"),
    Index("ix_book_category_category_book", "category_id", "book_id"),
)


class Author(TimestampMixin, Base):
    __tablename__ = "author"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    bio: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    avatar_path: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    books: Mapped[List["Book"]] = relationship(
        primaryjoin="Author.id == foreign(Book.author_id)",
        foreign_keys="Book.author_id",
        viewonly=True,
    )


class Category(TimestampMixin, Base):
    __tablename__ = "category"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    slug: Mapped[Optional[str]] = mapped_column(
        String(80), nullable=True, unique=True
    )
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    books: Mapped[List["Book"]] = relationship(
        secondary=book_category,
        primaryjoin="Category.id == foreign(book_category.c.category_id)",
        secondaryjoin="Book.id == foreign(book_category.c.book_id)",
        back_populates="categories",
    )


class Book(TimestampMixin, Base):
    __tablename__ = "book"
    __table_args__ = (
        CheckConstraint(
            "access_level IN (0, 1, 2)",
            name="ck_book_access_level",
        ),
        Index("ix_book_updated_id", "updated_at", "id"),
        Index("ix_book_access_updated", "access_level", "updated_at", "id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    author_id: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
        index=True,
    )
    source_key: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, unique=True
    )
    source_url: Mapped[Optional[str]] = mapped_column(
        String(1000), nullable=True, index=True
    )
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    cover_path: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    serial_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="unknown", server_default="unknown"
    )
    chapter_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    word_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    access_level: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )

    author: Mapped[Author] = relationship(
        primaryjoin="foreign(Book.author_id) == Author.id",
        foreign_keys="Book.author_id",
        viewonly=True,
    )
    categories: Mapped[List[Category]] = relationship(
        secondary=book_category,
        primaryjoin="Book.id == foreign(book_category.c.book_id)",
        secondaryjoin="Category.id == foreign(book_category.c.category_id)",
        back_populates="books",
    )
    items: Mapped[List["BookItem"]] = relationship(
        primaryjoin="Book.id == foreign(BookItem.book_id)",
        foreign_keys="BookItem.book_id",
        order_by="BookItem.seq_no",
        viewonly=True,
    )

    @property
    def category_names(self) -> List[str]:
        return [category.name for category in self.categories]


class BookItem(TimestampMixin, Base):
    __tablename__ = "book_item"
    __table_args__ = (
        UniqueConstraint("book_id", "seq_no", name="uq_book_item_book_seq"),
        Index("ix_book_item_book_seq_id", "book_id", "seq_no", "id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    book_id: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        index=True,
    )
    seq_no: Mapped[int] = mapped_column(Integer, nullable=False)
    chapter_name: Mapped[str] = mapped_column(String(255), nullable=False)
    content_path: Mapped[str] = mapped_column(String(500), nullable=False)
    item_source_url: Mapped[Optional[str]] = mapped_column(
        String(1000), nullable=True, index=True
    )
    content_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="active", server_default="active"
    )
    content_size_bytes: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    content_sha256: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    word_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )

    book: Mapped[Book] = relationship(
        primaryjoin="foreign(BookItem.book_id) == Book.id",
        foreign_keys="BookItem.book_id",
        viewonly=True,
    )


class DownloadMain(TimestampMixin, Base):
    __tablename__ = "download_main"
    __table_args__ = (
        CheckConstraint(
            "download_progress IN (0, 1, 2, 3, 4, 5)",
            name="ck_download_main_progress",
        ),
        CheckConstraint("chapter_count >= 0", name="ck_download_main_count"),
        CheckConstraint(
            "access_level IN (0, 1, 2)",
            name="ck_download_main_access_level",
        ),
        Index("ix_download_main_progress_id", "download_progress", "id"),
        Index("ix_download_main_created_id", "created_at", "id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    analysis_id: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True, unique=True, index=True
    )
    access_level: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    source_adapter: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, index=True
    )
    parser_version: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True
    )
    entry_kind: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    url: Mapped[str] = mapped_column(String(1000), nullable=False, index=True)
    chapter_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    processed_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    success_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    failed_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    download_progress: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    msg: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=""
    )
    book_id: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, index=True
    )
    worker_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    run_token: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    book: Mapped[Optional[Book]] = relationship(
        primaryjoin="foreign(DownloadMain.book_id) == Book.id",
        foreign_keys="DownloadMain.book_id",
        viewonly=True,
    )


class DownloadItem(TimestampMixin, Base):
    __tablename__ = "download_item"
    __table_args__ = (
        UniqueConstraint("main_id", "item_id", name="uq_download_item_main_item"),
        CheckConstraint(
            "download_progress IN (0, 1, 2, 3)",
            name="ck_download_item_progress",
        ),
        Index(
            "ix_download_item_main_progress_order",
            "main_id",
            "download_progress",
            "sort_order",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    main_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    item_id: Mapped[str] = mapped_column(String(128), nullable=False)
    item_no: Mapped[str] = mapped_column(String(128), nullable=False)
    item_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    volume_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    source_adapter: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    item_published_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False)
    content_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    download_progress: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    msg: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=""
    )
    content_path: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    book_item_id: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, index=True
    )
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    main: Mapped[DownloadMain] = relationship(
        primaryjoin="foreign(DownloadItem.main_id) == DownloadMain.id",
        foreign_keys="DownloadItem.main_id",
        viewonly=True,
    )


class DownloadProgress:
    NOT_STARTED = 0
    DOWNLOADING = 1
    COMPLETED = 2
    PAUSED = 3
    TERMINATED = 4
    FAILED = 5


class DownloadItemProgress:
    NOT_STARTED = 0
    DOWNLOADING = 1
    COMPLETED = 2
    FAILED = 3


class EbookImport(TimestampMixin, Base):
    __tablename__ = "ebook_import"
    __table_args__ = (
        CheckConstraint(
            "status IN (0, 1, 2, 3, 4, 5, 6, 7, 8)",
            name="ck_ebook_import_status",
        ),
        Index("ix_ebook_import_status_id", "status", "id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_ext: Mapped[str] = mapped_column(String(10), nullable=False)
    source_path: Mapped[str] = mapped_column(String(1000), nullable=False)
    converted_epub_path: Mapped[Optional[str]] = mapped_column(
        String(1000), nullable=True
    )
    source_sha256: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True, index=True
    )
    source_size: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    progress: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    status_message: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=""
    )
    detected_book_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    selected_book_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    generated_book_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    warnings_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="[]", server_default="[]"
    )
    error_msg: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=""
    )
    run_token: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    analyzed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class EbookImportBook(TimestampMixin, Base):
    __tablename__ = "ebook_import_book"
    __table_args__ = (
        UniqueConstraint(
            "import_id", "candidate_index", name="uq_ebook_import_book_index"
        ),
        Index("ix_ebook_import_book_import_selected", "import_id", "selected"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    import_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    candidate_index: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    display_title: Mapped[str] = mapped_column(String(255), nullable=False)
    author_name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source_section: Mapped[str] = mapped_column(String(1000), nullable=False, default="")
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    chapter_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    selected: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="1"
    )
    status: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    generated_book_id: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, index=True
    )
    error_msg: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=""
    )


class EbookImportItem(TimestampMixin, Base):
    __tablename__ = "ebook_import_item"
    __table_args__ = (
        UniqueConstraint(
            "import_book_id", "seq_no", name="uq_ebook_import_item_seq"
        ),
        Index("ix_ebook_import_item_import_status", "import_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    import_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    import_book_id: Mapped[int] = mapped_column(
        Integer, nullable=False, index=True
    )
    seq_no: Mapped[int] = mapped_column(Integer, nullable=False)
    chapter_name: Mapped[str] = mapped_column(String(255), nullable=False)
    source_href: Mapped[str] = mapped_column(String(1000), nullable=False, default="")
    staging_text_path: Mapped[str] = mapped_column(String(1000), nullable=False)
    word_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    error_msg: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=""
    )


class EbookImportStatus:
    UPLOADED = 0
    ANALYZING = 1
    AWAITING_CONFIRMATION = 2
    GENERATING = 3
    COMPLETED = 4
    FAILED = 5
    PARTIAL = 6
    CANCELED = 7
    QUEUED_ANALYSIS = 8


class StandardBook(TimestampMixin, Base):
    __tablename__ = "standard_book"
    __table_args__ = (
        Index("ix_standard_book_country", "country"),
        Index("ix_standard_book_author", "author"),
        Index("ix_standard_book_title", "title"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    original_title: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True
    )
    title_key: Mapped[str] = mapped_column(
        String(255), nullable=False, unique=True
    )
    country: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    author: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    translator: Mapped[str] = mapped_column(
        String(255), nullable=False, default=""
    )
    publish_time: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True
    )
    aliases: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="1"
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )


class BookAuthorAnalysisRun(TimestampMixin, Base):
    __tablename__ = "book_author_analysis_run"
    __table_args__ = (
        CheckConstraint(
            "status IN (0, 1, 2, 3, 4, 5, 6)",
            name="ck_author_analysis_status",
        ),
        Index("ix_author_analysis_status_id", "status", "id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    status: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    progress: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    total_books: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    matched_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    suggested_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    unmatched_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    saved_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    failed_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    error_msg: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=""
    )
    run_token: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class BookAuthorAnalysisItem(TimestampMixin, Base):
    __tablename__ = "book_author_analysis_item"
    __table_args__ = (
        UniqueConstraint(
            "run_id", "book_id", name="uq_author_analysis_run_book"
        ),
        Index("ix_author_analysis_item_run_status", "run_id", "review_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    book_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    standard_book_id: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, index=True
    )
    original_book_name: Mapped[str] = mapped_column(String(255), nullable=False)
    standard_title: Mapped[str] = mapped_column(
        String(255), nullable=False, default=""
    )
    matched_author: Mapped[str] = mapped_column(
        String(255), nullable=False, default=""
    )
    country: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    translator: Mapped[str] = mapped_column(
        String(255), nullable=False, default=""
    )
    match_type: Mapped[str] = mapped_column(
        String(20), nullable=False, default="unmatched"
    )
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0)
    selected: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    review_status: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    saved_author_id: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, index=True
    )
    error_msg: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=""
    )


class BookAuthorAnalysisStatus:
    QUEUED = 0
    ANALYZING = 1
    AWAITING_REVIEW = 2
    APPLYING = 3
    COMPLETED = 4
    FAILED = 5
    PARTIAL = 6


class Account(TimestampMixin, Base):
    __tablename__ = "account"
    __table_args__ = (
        CheckConstraint(
            "role IN ('user', 'admin')",
            name="ck_account_role",
        ),
        Index("ix_account_role_enabled", "role", "enabled"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(
        String(80), nullable=False, unique=True, index=True
    )
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(
        String(20), nullable=False, default="user", server_default="user"
    )
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="1"
    )
    failed_login_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    locked_until: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )
    last_login_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )
    password_changed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )


class AuthSession(TimestampMixin, Base):
    __tablename__ = "auth_session"
    __table_args__ = (
        Index("ix_auth_session_account_revoked", "account_id", "revoked_at"),
        Index("ix_auth_session_expires", "expires_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True
    )
    csrf_token_hash: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True
    )
    user_agent: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    ip_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    last_seen_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )
    revoked_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )


class AccountRole:
    USER = "user"
    ADMIN = "admin"

