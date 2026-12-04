from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import List

from charset_normalizer import from_bytes
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import (
    EbookImport,
    EbookImportBook,
    EbookImportItem,
    EbookImportStatus,
    utc_now,
)
from app.services.ebook_import.epub_parser import parse_epub
from app.services.ebook_import.mobi_converter import convert_mobi_to_epub
from app.services.ebook_import.text import (
    clean_html_to_text,
    normalize_text,
    split_merged_text,
    split_text_into_chapters,
)
from app.services.ebook_import.types import (
    EbookFormatError,
    ParsedBook,
    ParsedChapter,
    ParsedEbook,
)


class EbookAnalyzer:
    def __init__(self, settings: Settings):
        self.settings = settings

    def analyze(self, session: Session, import_id: int) -> None:
        job = session.get(EbookImport, import_id)
        if job is None:
            return
        try:
            source_path = self._resolve_job_path(job.source_path)
            workspace = self.settings.ebook_import_root / job.batch_id
            workspace.mkdir(parents=True, exist_ok=True)
            parsed = self._parse_source(job, source_path, workspace)
            self._validate_parsed(parsed)
            self._store_parsed(session, job, parsed)
            job.status = EbookImportStatus.AWAITING_CONFIRMATION
            job.progress = 100
            job.status_message = "预分析完成，请确认书名和章节目录"
            job.detected_book_count = len(parsed.books)
            job.selected_book_count = len(parsed.books)
            job.warnings_json = json.dumps(parsed.warnings, ensure_ascii=False)
            job.error_msg = ""
            job.analyzed_at = utc_now()
            job.updated_at = utc_now()
            session.commit()
        except Exception as exc:
            session.rollback()
            job = session.get(EbookImport, import_id)
            if job is not None:
                job.status = EbookImportStatus.FAILED
                job.error_msg = str(exc)[:4000]
                job.status_message = "预分析失败"
                job.updated_at = utc_now()
                session.commit()

    def _resolve_job_path(self, relative_path: str) -> Path:
        root = self.settings.ebook_import_root.resolve()
        path = (root / relative_path).resolve()
        try:
            path.relative_to(root)
        except ValueError as exc:
            raise EbookFormatError("电子书路径越界") from exc
        return path

    def _parse_source(
        self,
        job: EbookImport,
        source_path: Path,
        workspace: Path,
    ) -> ParsedEbook:
        extension = job.file_ext.lower()
        title_fallback = Path(job.original_filename).stem
        if extension == ".txt":
            return self._parse_txt(source_path, title_fallback)
        if extension == ".epub":
            return parse_epub(source_path, title_fallback)
        if extension in {".mobi", ".azw3"}:
            converted, calibre_error = convert_mobi_to_epub(
                source_path, workspace, self.settings
            )
            job.converted_epub_path = str(
                converted.relative_to(self.settings.ebook_import_root.resolve())
            )
            if converted.suffix.lower() == ".epub":
                parsed = parse_epub(converted, title_fallback)
                if calibre_error:
                    parsed.warnings.append(
                        "Calibre 转换失败，已使用纯 Python MOBI 兜底解析"
                    )
                return parsed
            html = converted.read_text(encoding="utf-8", errors="replace")
            text, heading = clean_html_to_text(html)
            chapters = split_text_into_chapters(text, fallback_prefix="第")
            return ParsedEbook(
                source_format=extension.lstrip("."),
                books=[
                    ParsedBook(
                        title=heading or title_fallback,
                        author_name="",
                        description="",
                        chapters=chapters,
                        confidence=0.8,
                    )
                ],
                warnings=[
                    "MOBI HTML 结果按标题和段落切分，可能需要人工确认章节"
                ],
            )
        raise EbookFormatError("仅支持 TXT、EPUB、MOBI 和 AZW3")

    def _parse_txt(self, path: Path, fallback_title: str) -> ParsedEbook:
        raw = path.read_bytes()
        best = from_bytes(raw).best()
        if best is None:
            raise EbookFormatError("无法识别 TXT 编码")
        text = str(best)
        sections, warnings = split_merged_text(text, fallback_title)
        books: List[ParsedBook] = []
        for index, (title, section_text, confidence) in enumerate(sections):
            chapters = split_text_into_chapters(
                section_text, fallback_prefix="第"
            )
            if not chapters:
                continue
            books.append(
                ParsedBook(
                    title=title,
                    author_name="",
                    description="",
                    chapters=chapters,
                    source_section=f"text:{index}",
                    confidence=confidence,
                )
            )
        return ParsedEbook(
            source_format="txt",
            books=books,
            warnings=warnings,
        )

    def _validate_parsed(self, parsed: ParsedEbook) -> None:
        if not parsed.books:
            raise EbookFormatError("没有识别到可用的小说正文")
        total_chapters = sum(len(book.chapters) for book in parsed.books)
        if total_chapters > self.settings.ebook_import_max_chapters:
            raise EbookFormatError(
                f"章节数量超过限制：{total_chapters} > "
                f"{self.settings.ebook_import_max_chapters}"
            )

    def _store_parsed(
        self,
        session: Session,
        job: EbookImport,
        parsed: ParsedEbook,
    ) -> None:
        existing_books = list(
            session.scalars(
                select(EbookImportBook).where(
                    EbookImportBook.import_id == job.id
                )
            ).all()
        )
        session.execute(
            delete(EbookImportItem).where(EbookImportItem.import_id == job.id)
        )
        session.execute(
            delete(EbookImportBook).where(EbookImportBook.import_id == job.id)
        )
        session.flush()

        chapters_root = (
            self.settings.ebook_import_root / job.batch_id / "chapters"
        )
        if chapters_root.exists():
            shutil.rmtree(chapters_root)
        chapters_root.mkdir(parents=True, exist_ok=True)

        now = utc_now()
        for book_index, parsed_book in enumerate(parsed.books):
            book = EbookImportBook(
                import_id=job.id,
                candidate_index=book_index,
                title=parsed_book.title,
                display_title=parsed_book.title,
                author_name=parsed_book.author_name,
                description=parsed_book.description,
                source_section=parsed_book.source_section,
                confidence=parsed_book.confidence,
                chapter_count=len(parsed_book.chapters),
                selected=True,
                status=0,
                error_msg="",
                created_at=now,
                updated_at=now,
            )
            session.add(book)
            session.flush()
            candidate_dir = chapters_root / f"candidate-{book_index}"
            candidate_dir.mkdir(parents=True, exist_ok=True)
            for chapter in parsed_book.chapters:
                normalized = normalize_text(chapter.text)
                relative_path = (
                    Path(job.batch_id)
                    / "chapters"
                    / f"candidate-{book_index}"
                    / f"{chapter.seq_no:04d}.txt"
                )
                staging_path = (
                    self.settings.ebook_import_root / relative_path
                )
                with staging_path.open(
                    "w", encoding="utf-8", newline="\n"
                ) as handle:
                    handle.write(normalized)
                encoded = normalized.encode("utf-8")
                session.add(
                    EbookImportItem(
                        import_id=job.id,
                        import_book_id=book.id,
                        seq_no=chapter.seq_no,
                        chapter_name=chapter.title,
                        source_href=chapter.source_href or "",
                        staging_text_path=relative_path.as_posix(),
                        word_count=len(re.sub(r"\s+", "", normalized)),
                        content_sha256=hashlib.sha256(encoded).hexdigest(),
                        status=0,
                        error_msg="",
                        created_at=now,
                        updated_at=now,
                    )
                )

