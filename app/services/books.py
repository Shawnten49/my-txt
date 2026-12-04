from __future__ import annotations

from typing import Iterable, Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.models import Author, Book
from app.services.pagination import Page


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def list_books(
    session: Session,
    page: int,
    page_size: int,
    access_levels: Optional[Iterable[int]] = None,
    query: str = "",
) -> Page[Book]:
    conditions = []
    if access_levels is not None:
        conditions.append(Book.access_level.in_(list(access_levels)))

    normalized_query = query.strip()
    joined_statement = select(Book)
    count_statement = select(func.count(Book.id))
    if normalized_query:
        pattern = f"%{_escape_like(normalized_query)}%"
        conditions.append(
            or_(
                Book.name.ilike(pattern, escape="\\"),
                Book.display_name.ilike(pattern, escape="\\"),
                Author.name.ilike(pattern, escape="\\"),
            )
        )
        joined_statement = joined_statement.outerjoin(
            Author, Author.id == Book.author_id
        )
        count_statement = count_statement.outerjoin(
            Author, Author.id == Book.author_id
        )

    if conditions:
        count_statement = count_statement.where(*conditions)
    total = session.scalar(count_statement) or 0
    statement = (
        joined_statement
        .options(joinedload(Book.author), selectinload(Book.categories))
    )
    if conditions:
        statement = statement.where(*conditions)
    statement = (
        statement
        .order_by(Book.updated_at.desc(), Book.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    books = list(session.scalars(statement).all())
    return Page(items=books, page=page, page_size=page_size, total=total)


def get_book_with_categories(session: Session, book_id: int) -> Optional[Book]:
    statement = (
        select(Book)
        .where(Book.id == book_id)
        .options(joinedload(Book.author), selectinload(Book.categories))
    )
    return session.scalar(statement)

