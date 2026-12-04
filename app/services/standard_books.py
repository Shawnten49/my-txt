from __future__ import annotations

import csv
import re
import unicodedata
from pathlib import Path
from typing import Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.config import PROJECT_ROOT
from app.models import StandardBook, utc_now
from app.services.pagination import Page


STANDARD_BOOKS_PATH = PROJECT_ROOT / "app" / "data" / "standard_books.csv"
PARENTHETICAL_RE = re.compile(r"[（(【［\[].*?[）)】］\]]")
DISPLAY_PUNCTUATION_RE = re.compile(
    r"[\s《》〈〉“”‘’\"'`.,，。:：;；!?！？、·•・\-—_～~()（）\[\]【】]"
)


def normalize_title(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value or "")
    normalized = PARENTHETICAL_RE.sub("", normalized)
    normalized = DISPLAY_PUNCTUATION_RE.sub("", normalized)
    return normalized.casefold()


def clean_title_for_display(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value or "")
    normalized = PARENTHETICAL_RE.sub("", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized.strip("《》〈〉“”‘’\"'`.,，。:：;；!?！？、")


def normalize_person_name(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value or "")
    normalized = DISPLAY_PUNCTUATION_RE.sub("", normalized)
    return normalized.casefold()


def alias_values(value: Optional[str]) -> list[str]:
    if not value:
        return []
    return [
        item.strip()
        for item in re.split(r"[|\n]", value)
        if item.strip()
    ]


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def seed_standard_books(session: Session) -> int:
    if not STANDARD_BOOKS_PATH.is_file():
        return 0
    inserted = 0
    with STANDARD_BOOKS_PATH.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for index, row in enumerate(reader):
            title = clean_title_for_display(row.get("title") or "")
            if not title:
                continue
            title_key = normalize_title(title)
            if not title_key:
                continue
            exists = session.scalar(
                select(StandardBook.id).where(
                    StandardBook.title_key == title_key
                )
            )
            if exists is not None:
                continue
            now = utc_now()
            session.add(
                StandardBook(
                    title=title,
                    original_title=(row.get("original_title") or "").strip()
                    or None,
                    title_key=title_key,
                    country=(row.get("country") or "").strip(),
                    author=(row.get("author") or "").strip(),
                    translator=(row.get("translator") or "").strip(),
                    publish_time=(row.get("publish_time") or "").strip()
                    or None,
                    aliases=(row.get("aliases") or "").strip() or None,
                    notes=(row.get("notes") or "").strip() or None,
                    enabled=True,
                    sort_order=index,
                    created_at=now,
                    updated_at=now,
                )
            )
            inserted += 1
    session.commit()
    return inserted


def list_standard_books(
    session: Session,
    page: int,
    page_size: int,
    query: str = "",
) -> Page[StandardBook]:
    conditions = []
    query = query.strip()
    if query:
        pattern = f"%{_escape_like(query)}%"
        conditions.append(
            or_(
                StandardBook.title.ilike(pattern, escape="\\"),
                StandardBook.author.ilike(pattern, escape="\\"),
                StandardBook.country.ilike(pattern, escape="\\"),
                StandardBook.translator.ilike(pattern, escape="\\"),
                StandardBook.aliases.ilike(pattern, escape="\\"),
            )
        )
    count_statement = select(func.count(StandardBook.id))
    statement = select(StandardBook)
    if conditions:
        count_statement = count_statement.where(*conditions)
        statement = statement.where(*conditions)
    total = session.scalar(count_statement) or 0
    items = list(
        session.scalars(
            statement.order_by(
                StandardBook.sort_order,
                StandardBook.id,
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return Page(items=items, page=page, page_size=page_size, total=total)


def get_standard_book(
    session: Session, standard_book_id: int
) -> Optional[StandardBook]:
    return session.get(StandardBook, standard_book_id)


def save_standard_book(
    session: Session,
    *,
    title: str,
    original_title: str,
    country: str,
    author: str,
    translator: str,
    publish_time: str,
    aliases: str,
    notes: str,
    enabled: bool,
    standard_book_id: Optional[int] = None,
) -> StandardBook:
    clean_title = clean_title_for_display(title)
    if not clean_title:
        raise ValueError("标准书名不能为空")
    title_key = normalize_title(clean_title)
    if not title_key:
        raise ValueError("标准书名无法生成有效匹配键")
    duplicate = session.scalar(
        select(StandardBook).where(
            StandardBook.title_key == title_key,
            StandardBook.id != (standard_book_id or 0),
        )
    )
    if duplicate is not None:
        raise ValueError(f"标准书名已存在：{duplicate.title}")

    book = (
        session.get(StandardBook, standard_book_id)
        if standard_book_id
        else None
    )
    if standard_book_id and book is None:
        raise ValueError("标准书籍不存在")
    now = utc_now()
    if book is None:
        book = StandardBook(
            title=clean_title,
            original_title=original_title.strip() or None,
            title_key=title_key,
            country=country.strip(),
            author=author.strip(),
            translator=translator.strip(),
            publish_time=publish_time.strip() or None,
            aliases=aliases.strip() or None,
            notes=notes.strip() or None,
            enabled=enabled,
            sort_order=999999,
            created_at=now,
            updated_at=now,
        )
        session.add(book)
    else:
        book.title = clean_title
        book.original_title = original_title.strip() or None
        book.title_key = title_key
        book.country = country.strip()
        book.author = author.strip()
        book.translator = translator.strip()
        book.publish_time = publish_time.strip() or None
        book.aliases = aliases.strip() or None
        book.notes = notes.strip() or None
        book.enabled = enabled
        book.updated_at = now
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise
    session.refresh(book)
    return book

