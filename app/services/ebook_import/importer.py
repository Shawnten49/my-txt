from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import UNCATEGORIZED_SLUG, UNKNOWN_AUTHOR_ID
from app.models import (
    Book,
    BookItem,
    Category,
    EbookImport,
    EbookImportBook,
    EbookImportItem,
    EbookImportStatus,
    book_category,
    utc_now,
)


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", dir=str(path.parent)
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, path)
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


class EbookGenerator:
    def __init__(self, settings: Settings):
        self.settings = settings

    def generate(self, session: Session, import_id: int) -> None:
        job = session.get(EbookImport, import_id)
        if job is None:
            return
        candidates = list(
            session.scalars(
                select(EbookImportBook)
                .where(
                    EbookImportBook.import_id == import_id,
                    EbookImportBook.selected.is_(True),
                )
                .order_by(EbookImportBook.candidate_index)
            ).all()
        )
        if not candidates:
            job.status = EbookImportStatus.FAILED
            job.error_msg = "没有选择要导入的书籍"
            job.updated_at = utc_now()
            session.commit()
            return

        success = 0
        failed = 0
        for candidate in candidates:
            try:
                self._generate_candidate(session, job, candidate)
                candidate.status = 2
                candidate.error_msg = ""
                success += 1
                job.generated_book_count = success
                job.progress = int(
                    (success + failed) * 100 / len(candidates)
                )
                session.commit()
            except Exception as exc:
                session.rollback()
                candidate = session.get(EbookImportBook, candidate.id)
                job = session.get(EbookImport, import_id)
                if candidate is not None:
                    candidate.status = 3
                    candidate.error_msg = str(exc)[:2000]
                if job is not None:
                    job.status_message = f"《{candidate.display_title}》生成失败"
                    job.updated_at = utc_now()
                session.commit()
                failed += 1

        job = session.get(EbookImport, import_id)
        if job is None:
            return
        job.generated_book_count = success
        job.progress = 100
        job.completed_at = utc_now()
        job.updated_at = utc_now()
        if failed == 0:
            job.status = EbookImportStatus.COMPLETED
            job.status_message = "电子书导入完成"
        elif success == 0:
            job.status = EbookImportStatus.FAILED
            job.status_message = "电子书导入失败"
        else:
            job.status = EbookImportStatus.PARTIAL
            job.status_message = f"导入完成，成功 {success} 本，失败 {failed} 本"
        session.commit()

    def _generate_candidate(
        self,
        session: Session,
        job: EbookImport,
        candidate: EbookImportBook,
    ) -> None:
        candidate.status = 1
        candidate.updated_at = utc_now()
        session.commit()

        # Author inference is intentionally disabled until a reliable rule exists.
        author_id = UNKNOWN_AUTHOR_ID
        category = session.scalar(
            select(Category).where(Category.slug == UNCATEGORIZED_SLUG)
        )
        if category is None:
            raise RuntimeError("未分类记录不存在")

        source_key = (
            f"ebook:{job.source_sha256}:{candidate.candidate_index}"
        )
        book = session.scalar(
            select(Book).where(Book.source_key == source_key)
        )
        now = utc_now()
        if book is None:
            book = Book(
                name=candidate.display_title,
                display_name=candidate.display_title,
                author_id=author_id,
                source_key=source_key,
                source_url=None,
                description=candidate.description,
                cover_path=None,
                serial_status="unknown",
                chapter_count=0,
                word_count=0,
                created_at=now,
                updated_at=now,
            )
            session.add(book)
            session.flush()
        else:
            book.name = candidate.display_title
            book.display_name = candidate.display_title
            book.author_id = author_id
            book.description = candidate.description
            book.updated_at = now

        category_link = session.scalar(
            select(book_category.c.id).where(
                book_category.c.book_id == book.id,
                book_category.c.category_id == category.id,
            )
        )
        if category_link is None:
            session.execute(
                book_category.insert().values(
                    book_id=book.id,
                    category_id=category.id,
                    created_at=now,
                )
            )

        chapters = list(
            session.scalars(
                select(EbookImportItem)
                .where(EbookImportItem.import_book_id == candidate.id)
                .order_by(EbookImportItem.seq_no)
            ).all()
        )
        for chapter in chapters:
            staging = self._safe_import_path(chapter.staging_text_path)
            if not staging.is_file():
                raise RuntimeError(
                    f"暂存章节不存在：{chapter.staging_text_path}"
                )
            text = staging.read_text(encoding="utf-8")
            normalized = text.replace("\r\n", "\n").replace("\r", "\n")
            relative = (
                Path("books")
                / str(book.id)
                / f"{chapter.seq_no:04d}.txt"
            )
            destination = (
                self.settings.content_root / relative
            ).resolve()
            try:
                destination.relative_to(self.settings.content_root.resolve())
            except ValueError as exc:
                raise RuntimeError("正式章节路径越界") from exc
            _atomic_write_text(destination, normalized)
            word_count = len(re.sub(r"\s+", "", normalized))
            digest = hashlib.sha256(
                normalized.encode("utf-8")
            ).hexdigest()
            book_item = session.scalar(
                select(BookItem).where(
                    BookItem.book_id == book.id,
                    BookItem.seq_no == chapter.seq_no,
                )
            )
            if book_item is None:
                book_item = BookItem(
                    book_id=book.id,
                    seq_no=chapter.seq_no,
                    chapter_name=chapter.chapter_name,
                    content_path=relative.as_posix(),
                    item_source_url=None,
                    content_status="active" if normalized.strip() else "empty",
                    content_size_bytes=len(normalized.encode("utf-8")),
                    content_sha256=digest,
                    word_count=word_count,
                    created_at=now,
                    updated_at=now,
                )
                session.add(book_item)
            else:
                book_item.chapter_name = chapter.chapter_name
                book_item.content_path = relative.as_posix()
                book_item.content_status = (
                    "active" if normalized.strip() else "empty"
                )
                book_item.content_size_bytes = len(
                    normalized.encode("utf-8")
                )
                book_item.content_sha256 = digest
                book_item.word_count = word_count
                book_item.updated_at = now
            chapter.status = 1
            chapter.error_msg = ""
            chapter.updated_at = now

        session.flush()
        book.chapter_count = (
            session.scalar(
                select(func.count(BookItem.id)).where(
                    BookItem.book_id == book.id
                )
            )
            or 0
        )
        book.word_count = (
            session.scalar(
                select(func.coalesce(func.sum(BookItem.word_count), 0))
                .where(BookItem.book_id == book.id)
            )
            or 0
        )
        book.updated_at = now
        candidate.generated_book_id = book.id
        candidate.updated_at = now
        session.commit()

    def _safe_import_path(self, relative_path: str) -> Path:
        root = self.settings.ebook_import_root.resolve()
        path = (root / relative_path).resolve()
        try:
            path.relative_to(root)
        except ValueError as exc:
            raise RuntimeError("暂存章节路径越界") from exc
        return path

