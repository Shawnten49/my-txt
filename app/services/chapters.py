from __future__ import annotations

import re
from functools import lru_cache
from math import ceil
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.config import Settings
from app.models import Book, BookItem
from app.services.pagination import Page


MAX_CHAPTER_BYTES = 5 * 1024 * 1024


class ContentError(Exception):
    pass


class ContentPathError(ContentError):
    pass


class ContentNotFoundError(ContentError):
    pass


def list_book_chapters(
    session: Session, book_id: int, page: int, page_size: int
) -> Page[BookItem]:
    total = (
        session.scalar(
            select(func.count(BookItem.id)).where(BookItem.book_id == book_id)
        )
        or 0
    )
    statement = (
        select(BookItem)
        .where(BookItem.book_id == book_id)
        .order_by(BookItem.seq_no.asc(), BookItem.id.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    items = list(session.scalars(statement).all())
    return Page(items=items, page=page, page_size=page_size, total=total)


def get_chapter(session: Session, book_id: int, chapter_id: int) -> Optional[BookItem]:
    statement = (
        select(BookItem)
        .where(BookItem.id == chapter_id, BookItem.book_id == book_id)
        .options(joinedload(BookItem.book).joinedload(Book.author))
    )
    return session.scalar(statement)


def get_adjacent_chapters(
    session: Session, book_id: int, current_seq_no: int
) -> Tuple[Optional[BookItem], Optional[BookItem]]:
    previous = session.scalar(
        select(BookItem)
        .where(
            BookItem.book_id == book_id,
            BookItem.seq_no < current_seq_no,
            BookItem.content_status == "active",
        )
        .order_by(BookItem.seq_no.desc())
        .limit(1)
    )
    following = session.scalar(
        select(BookItem)
        .where(
            BookItem.book_id == book_id,
            BookItem.seq_no > current_seq_no,
            BookItem.content_status == "active",
        )
        .order_by(BookItem.seq_no.asc())
        .limit(1)
    )
    return previous, following


def get_reader_chapter_payload(
    session: Session,
    settings: Settings,
    book_id: int,
    chapter_id: int,
) -> Optional[Dict]:
    chapter = get_chapter(session, book_id=book_id, chapter_id=chapter_id)
    if chapter is None:
        return None

    previous_chapter, next_chapter = get_adjacent_chapters(
        session,
        book_id=book_id,
        current_seq_no=chapter.seq_no,
    )
    catalog_page = catalog_page_for_chapter(
        session,
        book_id=book_id,
        seq_no=chapter.seq_no,
        page_size=settings.chapters_page_size,
    )
    paragraphs: List[str] = []
    content_error = None
    try:
        text = read_chapter_text(settings, chapter)
        paragraphs = text_to_paragraphs(text)
    except ContentError as exc:
        content_error = str(exc)

    return {
        "chapter": chapter,
        "book": chapter.book,
        "previous_chapter": previous_chapter,
        "next_chapter": next_chapter,
        "catalog_page": catalog_page,
        "paragraphs": paragraphs,
        "content_error": content_error,
    }


def catalog_page_for_chapter(
    session: Session, book_id: int, seq_no: int, page_size: int
) -> int:
    position = (
        session.scalar(
            select(func.count(BookItem.id)).where(
                BookItem.book_id == book_id,
                BookItem.seq_no <= seq_no,
            )
        )
        or 0
    )
    return max(1, ceil(position / page_size))


def _validate_content_path(settings: Settings, relative_path: str) -> Path:
    relative = Path(relative_path)
    if relative.is_absolute() or ".." in relative.parts:
        raise ContentPathError("正文路径不合法")

    root = settings.content_root.resolve()
    candidate = (root / relative).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise ContentPathError("正文路径越界") from exc
    return candidate


@lru_cache(maxsize=256)
def _read_cached_text(path_text: str, mtime_ns: int, size: int) -> str:
    del mtime_ns, size
    path = Path(path_text)
    try:
        return path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        return path.read_text(encoding="gb18030")


def read_chapter_text(settings: Settings, item: BookItem) -> str:
    if item.content_status == "empty":
        return ""

    path = _validate_content_path(settings, item.content_path)
    if not path.is_file():
        raise ContentNotFoundError("章节正文文件不存在")

    stat = path.stat()
    if stat.st_size > MAX_CHAPTER_BYTES:
        raise ContentError("章节正文文件过大")
    return _read_cached_text(str(path), stat.st_mtime_ns, stat.st_size)


def text_to_paragraphs(text: str) -> List[str]:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    return [
        re.sub(r"^[\s\u3000]+|[\s\u3000]+$", "", line)
        for line in normalized.splitlines()
        if line.strip()
    ]


def calculate_content_metadata(text: str) -> Tuple[int, int, str]:
    import hashlib

    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    encoded = normalized.encode("utf-8")
    word_count = len(re.sub(r"\s+", "", normalized))
    digest = hashlib.sha256(encoded).hexdigest()
    return len(encoded), word_count, digest

