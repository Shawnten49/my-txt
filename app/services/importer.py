from __future__ import annotations

import hashlib
import os
import re
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import UNCATEGORIZED_SLUG, UNKNOWN_AUTHOR_ID
from app.models import Author, Book, BookItem, Category


CHAPTER_FILENAME_RE = re.compile(r"^\s*(\d+)\s*(?:[.、_\-—]\s*)?(.*?)\s*$")


@dataclass
class ImportReport:
    dry_run: bool = False
    books_created: int = 0
    books_updated: int = 0
    chapters_created: int = 0
    chapters_updated: int = 0
    empty_chapters: int = 0
    missing_chapters: int = 0
    ignored_files: int = 0
    warnings: List[str] = field(default_factory=list)
    book_names: List[str] = field(default_factory=list)

    def merge(self, other: "ImportReport") -> None:
        self.books_created += other.books_created
        self.books_updated += other.books_updated
        self.chapters_created += other.chapters_created
        self.chapters_updated += other.chapters_updated
        self.empty_chapters += other.empty_chapters
        self.missing_chapters += other.missing_chapters
        self.ignored_files += other.ignored_files
        self.warnings.extend(other.warnings)
        self.book_names.extend(other.book_names)


@dataclass(frozen=True)
class ChapterSource:
    source_path: Path
    seq_no: int
    chapter_name: str


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def read_source_text(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        text = path.read_text(encoding="gb18030")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def parse_chapter_filename(path: Path) -> ChapterSource:
    match = CHAPTER_FILENAME_RE.match(path.stem)
    if not match:
        raise ValueError(f"无法解析章节文件名：{path.name}")

    seq_no = int(match.group(1))
    if seq_no <= 0:
        raise ValueError(f"章节序号必须大于 0：{path.name}")

    chapter_name = match.group(2).strip()
    if not chapter_name:
        chapter_name = f"第{seq_no}章"
    return ChapterSource(path, seq_no, chapter_name)


def discover_chapters(book_dir: Path) -> Tuple[Dict[int, ChapterSource], int]:
    chapters: Dict[int, ChapterSource] = {}
    ignored_files = 0
    for path in sorted(book_dir.iterdir(), key=lambda value: value.name):
        if not path.is_file() or path.name.startswith("."):
            if path.is_file():
                ignored_files += 1
            continue
        if path.suffix.lower() != ".txt":
            ignored_files += 1
            continue
        parsed = parse_chapter_filename(path)
        if parsed.seq_no in chapters:
            raise ValueError(
                f"{book_dir.name} 存在重复章节序号 {parsed.seq_no}："
                f"{chapters[parsed.seq_no].source_path.name} 和 {path.name}"
            )
        chapters[parsed.seq_no] = parsed
    return dict(sorted(chapters.items())), ignored_files


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    file_descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", dir=str(path.parent)
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(file_descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(str(temporary_path), str(path))
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


def _set_book_categories(book: Book, category: Category, dry_run: bool) -> None:
    if dry_run:
        return
    if all(existing.id != category.id for existing in book.categories):
        book.categories.append(category)


def _find_or_create_book(
    session: Session,
    book_dir: Path,
    dry_run: bool,
    report: ImportReport,
) -> Book:
    source_key = f"directory:{book_dir.name}"
    book = session.scalar(select(Book).where(Book.source_key == source_key))
    now = _utc_now()

    if book is None:
        report.books_created += 1
        book = Book(
            name=book_dir.name,
            display_name=book_dir.name,
            author_id=UNKNOWN_AUTHOR_ID,
            source_key=source_key,
            serial_status="unknown",
            chapter_count=0,
            word_count=0,
            created_at=now,
            updated_at=now,
        )
        if not dry_run:
            session.add(book)
            session.flush()
    else:
        report.books_updated += 1
        if not dry_run:
            book.name = book_dir.name
            if not book.display_name:
                book.display_name = book_dir.name
            book.author_id = UNKNOWN_AUTHOR_ID
            book.updated_at = now

    return book


def _import_book(
    session: Session,
    book_dir: Path,
    content_root: Path,
    dry_run: bool,
) -> ImportReport:
    report = ImportReport(dry_run=dry_run)

    unknown_author = session.get(Author, UNKNOWN_AUTHOR_ID)
    if unknown_author is None:
        raise RuntimeError("作者不详记录不存在，请先初始化数据库")

    category = session.scalar(
        select(Category).where(Category.slug == UNCATEGORIZED_SLUG)
    )
    if category is None:
        raise RuntimeError("未分类记录不存在，请先初始化数据库")

    chapters, ignored_files = discover_chapters(book_dir)
    report.ignored_files += ignored_files
    if not chapters:
        report.warnings.append(f"{book_dir.name} 没有 TXT 章节，已跳过")
        return report

    book = _find_or_create_book(session, book_dir, dry_run, report)
    _set_book_categories(book, category, dry_run)
    report.book_names.append(book_dir.name)

    existing_items: Dict[int, BookItem] = {}
    if book.id is not None:
        existing_items = {
            item.seq_no: item
            for item in session.scalars(
                select(BookItem).where(BookItem.book_id == book.id)
            ).all()
        }

    discovered_seq_numbers = set(chapters)
    for seq_no, chapter in chapters.items():
        text = read_source_text(chapter.source_path)
        normalized = text.replace("\r\n", "\n").replace("\r", "\n")
        encoded = normalized.encode("utf-8")
        word_count = len(re.sub(r"\s+", "", normalized))
        content_status = "active" if normalized.strip() else "empty"
        if content_status == "empty":
            report.empty_chapters += 1
            report.warnings.append(
                f"{book_dir.name}/{chapter.source_path.name} 是空文件，已导入为占位章节"
            )
        item = existing_items.get(seq_no)
        if item is None:
            report.chapters_created += 1
            relative_path = Path("books") / f"{book.id}" / f"{seq_no:04d}.txt"
        else:
            report.chapters_updated += 1
            relative_path = Path(item.content_path)

        if not dry_run:
            absolute_path = (content_root / relative_path).resolve()
            content_root_resolved = content_root.resolve()
            try:
                absolute_path.relative_to(content_root_resolved)
            except ValueError as exc:
                raise RuntimeError(f"正文目标路径越界：{absolute_path}") from exc
            _atomic_write_text(absolute_path, normalized)

        now = _utc_now()
        digest = hashlib.sha256(encoded).hexdigest()
        if item is None:
            item = BookItem(
                book_id=book.id,
                seq_no=seq_no,
                chapter_name=chapter.chapter_name,
                content_path=relative_path.as_posix(),
                content_status=content_status,
                content_size_bytes=len(encoded),
                content_sha256=digest,
                word_count=word_count,
                created_at=now,
                updated_at=now,
            )
            if not dry_run:
                session.add(item)
                existing_items[seq_no] = item
        elif not dry_run:
            item.chapter_name = chapter.chapter_name
            item.content_path = relative_path.as_posix()
            item.content_status = content_status
            item.content_size_bytes = len(encoded)
            item.content_sha256 = digest
            item.word_count = word_count
            item.updated_at = now

    for seq_no, item in existing_items.items():
        if seq_no not in discovered_seq_numbers and item.content_status != "missing":
            report.missing_chapters += 1
            report.warnings.append(
                f"{book_dir.name} 第 {seq_no} 章在本次导入源中不存在，已标记为缺失"
            )
            if not dry_run:
                item.content_status = "missing"
                item.content_size_bytes = 0
                item.content_sha256 = None
                item.word_count = 0
                item.updated_at = _utc_now()

    if not dry_run:
        session.flush()
        all_items = list(
            session.scalars(
                select(BookItem).where(BookItem.book_id == book.id)
            ).all()
        )
        book.chapter_count = len(all_items)
        book.word_count = sum(item.word_count for item in all_items)
        book.updated_at = _utc_now()

    return report


def import_library(
    session: Session,
    source_root: Path,
    content_root: Path,
    dry_run: bool = False,
) -> ImportReport:
    source_root = source_root.resolve()
    content_root = content_root.resolve()
    if not source_root.is_dir():
        raise FileNotFoundError(f"导入源目录不存在：{source_root}")

    total_report = ImportReport(dry_run=dry_run)
    book_directories = [
        path
        for path in sorted(source_root.iterdir(), key=lambda value: value.name)
        if path.is_dir() and not path.name.startswith(".")
    ]
    if not book_directories:
        raise ValueError(f"导入源目录中没有小说目录：{source_root}")

    try:
        for book_dir in book_directories:
            book_report = _import_book(
                session=session,
                book_dir=book_dir,
                content_root=content_root,
                dry_run=dry_run,
            )
            total_report.merge(book_report)
        if not dry_run:
            session.commit()
        else:
            session.rollback()
    except Exception:
        session.rollback()
        raise

    return total_report

