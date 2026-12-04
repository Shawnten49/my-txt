from __future__ import annotations

from typing import Iterator

from fastapi import Request
from sqlalchemy import create_engine, event, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.models import Author, Base, Category, utc_now


UNKNOWN_AUTHOR_ID = 0
UNCATEGORIZED_SLUG = "uncategorized"


def _configure_sqlite(engine: Engine) -> None:
    if engine.dialect.name != "sqlite":
        return

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()


def create_database_engine(database_url: str) -> Engine:
    connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
    engine = create_engine(
        database_url,
        future=True,
        pool_pre_ping=True,
        connect_args=connect_args,
    )
    _configure_sqlite(engine)
    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def seed_reference_data(session: Session) -> None:
    unknown_author = session.get(Author, UNKNOWN_AUTHOR_ID)
    if unknown_author is None:
        now = utc_now()
        unknown_author = Author(
            id=UNKNOWN_AUTHOR_ID,
            name="作者不详",
            bio=None,
            avatar_path=None,
            created_at=now,
            updated_at=now,
        )
        session.add(unknown_author)

    category = session.scalar(
        select(Category).where(Category.slug == UNCATEGORIZED_SLUG)
    )
    if category is None:
        now = utc_now()
        category = Category(
            name="未分类",
            slug=UNCATEGORIZED_SLUG,
            description="导入时未提供分类的小说",
            sort_order=9999,
            created_at=now,
            updated_at=now,
        )
        session.add(category)

    session.commit()


def init_database(engine: Engine) -> None:
    Base.metadata.create_all(bind=engine)
    session_factory = create_session_factory(engine)
    with session_factory() as session:
        seed_reference_data(session)
        from app.services.standard_books import seed_standard_books
        from app.auth import seed_admin_account

        seed_standard_books(session)
        seed_admin_account(session)


def get_db(request: Request) -> Iterator[Session]:
    session_factory = request.app.state.session_factory
    with session_factory() as session:
        yield session

