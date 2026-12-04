from __future__ import annotations

import hashlib
import logging
import os
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Tuple

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db import UNCATEGORIZED_SLUG, UNKNOWN_AUTHOR_ID
from app.models import (
    Author,
    Book,
    BookItem,
    Category,
    DownloadItem,
    DownloadItemProgress,
    DownloadMain,
    DownloadProgress,
    book_category,
)
from app.services.chapters import calculate_content_metadata
from app.services.lifecycle import BOOK_LIFECYCLE_LOCK
from app.services.scraper.service import NovelScraper


logger = logging.getLogger(__name__)


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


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


def chapter_display_name(item: DownloadItem) -> str:
    item_no = (item.item_no or "").strip()
    item_name = (item.item_name or "").strip()
    if not item_name or item_name == item_no:
        return item_no or f"第{item.sort_order}章"
    if item_name.startswith(item_no):
        return item_name
    return f"{item_no} {item_name}".strip()


class DownloadWorker:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        settings: Settings,
        scraper: NovelScraper,
    ):
        self.session_factory = session_factory
        self.settings = settings
        self.scraper = scraper
        self.worker_id = uuid.uuid4().hex
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self.recover_interrupted_tasks()
        self._thread = threading.Thread(
            target=self._run,
            name="novel-download-worker",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=12)

    def recover_interrupted_tasks(self) -> None:
        now = utc_now()
        with self.session_factory() as session:
            failed_main_ids = list(
                session.scalars(
                    select(DownloadMain.id).where(
                        DownloadMain.download_progress
                        == DownloadProgress.DOWNLOADING
                    )
                ).all()
            )
            if failed_main_ids:
                session.execute(
                    update(DownloadMain)
                    .where(DownloadMain.id.in_(failed_main_ids))
                    .values(
                        download_progress=DownloadProgress.NOT_STARTED,
                        worker_id=None,
                        run_token=None,
                        msg="服务重启后恢复任务",
                        updated_at=now,
                    )
                )
                session.execute(
                    update(DownloadItem)
                    .where(
                        DownloadItem.main_id.in_(failed_main_ids),
                        DownloadItem.download_progress
                        == DownloadItemProgress.DOWNLOADING,
                    )
                    .values(
                        download_progress=DownloadItemProgress.NOT_STARTED,
                        msg="",
                        updated_at=now,
                    )
                )
                session.commit()

    def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                processed = self.run_once()
            except Exception:
                logger.exception("下载工作线程发生未处理异常")
                processed = False
            if not processed:
                self._stop_event.wait(self.settings.download_poll_seconds)

    def run_once(self) -> bool:
        claim = self._claim_next_task()
        if claim is None:
            return False
        main_id, run_token = claim
        try:
            self._process_main(main_id, run_token)
        except Exception as exc:
            logger.exception("下载任务 %s 处理失败", main_id)
            self._mark_main_failed(main_id, str(exc), run_token)
        return True

    def _claim_next_task(self) -> Optional[Tuple[int, str]]:
        with BOOK_LIFECYCLE_LOCK:
            with self.session_factory() as session:
                for _attempt in range(5):
                    candidate_id = session.scalar(
                        select(DownloadMain.id)
                        .where(
                            DownloadMain.download_progress
                            == DownloadProgress.NOT_STARTED
                        )
                        .order_by(DownloadMain.id.asc())
                        .limit(1)
                    )
                    if candidate_id is None:
                        return None
                    run_token = uuid.uuid4().hex
                    result = session.execute(
                        update(DownloadMain)
                        .where(
                            DownloadMain.id == candidate_id,
                            DownloadMain.download_progress
                            == DownloadProgress.NOT_STARTED,
                        )
                        .values(
                            download_progress=DownloadProgress.DOWNLOADING,
                            worker_id=self.worker_id,
                            run_token=run_token,
                            started_at=utc_now(),
                            updated_at=utc_now(),
                            msg="",
                        )
                    )
                    session.commit()
                    if result.rowcount == 1:
                        return candidate_id, run_token
                return None

    def _process_main(self, main_id: int, run_token: str) -> None:
        with self.session_factory() as session:
            main = session.get(DownloadMain, main_id)
            if main is None:
                return
            if not self._run_is_active(session, main_id, run_token):
                return
            book = self._ensure_book(session, main)
            if book is None:
                return

        with self.session_factory() as session:
            main = session.get(DownloadMain, main_id)
            if main is None or not self._run_is_active(
                session, main_id, run_token
            ):
                return
            item_ids = list(
                session.scalars(
                    select(DownloadItem.id)
                    .where(
                        DownloadItem.main_id == main_id,
                        DownloadItem.download_progress.in_(
                            [
                                DownloadItemProgress.NOT_STARTED,
                                DownloadItemProgress.DOWNLOADING,
                            ]
                        ),
                    )
                    .order_by(DownloadItem.sort_order.asc())
                ).all()
            )

        for item_id in item_ids:
            if self._stop_event.is_set():
                return
            with self.session_factory() as session:
                active = self._run_is_active(session, main_id, run_token)
            if not active:
                return
            self._process_item(main_id, item_id, run_token)
            if self.settings.download_request_delay_seconds > 0:
                if self._stop_event.wait(
                    self.settings.download_request_delay_seconds
                ):
                    return

        self._finish_main(main_id, run_token)

    def _run_is_active(
        self, session: Session, main_id: int, run_token: str
    ) -> bool:
        row = session.execute(
            select(
                DownloadMain.download_progress,
                DownloadMain.run_token,
            ).where(DownloadMain.id == main_id)
        ).first()
        return bool(
            row
            and row.download_progress == DownloadProgress.DOWNLOADING
            and row.run_token == run_token
        )

    def _ensure_book(self, session: Session, main: DownloadMain) -> Optional[Book]:
        author = session.get(Author, UNKNOWN_AUTHOR_ID)
        if author is None:
            raise RuntimeError("作者不详记录不存在")
        category = session.scalar(
            select(Category).where(Category.slug == UNCATEGORIZED_SLUG)
        )
        if category is None:
            raise RuntimeError("未分类记录不存在")

        source_key = "download:" + hashlib.sha256(main.url.encode("utf-8")).hexdigest()
        book = session.scalar(select(Book).where(Book.source_key == source_key))
        now = utc_now()
        if book is None:
            book = Book(
                name=main.title,
                display_name=main.title,
                author_id=UNKNOWN_AUTHOR_ID,
                source_key=source_key,
                source_url=main.url,
                description=None,
                cover_path=None,
                serial_status="unknown",
                chapter_count=0,
                word_count=0,
                access_level=main.access_level,
                created_at=now,
                updated_at=now,
            )
            session.add(book)
            session.flush()
        else:
            book.name = main.title
            book.display_name = main.title
            book.author_id = UNKNOWN_AUTHOR_ID
            book.source_url = main.url
            book.updated_at = now

        link_exists = session.scalar(
            select(book_category.c.id).where(
                book_category.c.book_id == book.id,
                book_category.c.category_id == category.id,
            )
        )
        if link_exists is None:
            session.execute(
                book_category.insert().values(
                    book_id=book.id,
                    category_id=category.id,
                    created_at=now,
                )
            )

        main.book_id = book.id
        main.updated_at = now
        try:
            session.commit()
        except Exception:
            session.rollback()
            raise
        return book

    def _process_item(
        self, main_id: int, item_id: int, run_token: str
    ) -> None:
        with self.session_factory() as session:
            item = session.get(DownloadItem, item_id)
            main = session.get(DownloadMain, main_id)
            if item is None or main is None:
                return
            if item.download_progress == DownloadItemProgress.COMPLETED:
                return
            if not self._run_is_active(session, main_id, run_token):
                return
            book = session.get(Book, main.book_id) if main.book_id else None
            if book is None:
                raise RuntimeError("下载任务关联的小说不存在")

            item.download_progress = DownloadItemProgress.DOWNLOADING
            item.attempt_count += 1
            item.started_at = item.started_at or utc_now()
            item.updated_at = utc_now()
            session.commit()

        last_error = ""
        text = None
        while True:
            try:
                text = self.scraper.fetch_chapter_text(
                    item.content_url,
                    preferred_strategy=main.source_adapter,
                )
                break
            except Exception as exc:
                with self.session_factory() as check_session:
                    if not self._run_is_active(
                        check_session, main_id, run_token
                    ):
                        return
                last_error = str(exc)
                if item.attempt_count >= self.settings.download_max_attempts:
                    break
                delay = self.settings.download_retry_base_seconds * (
                    2 ** (item.attempt_count - 1)
                )
                if self._stop_event.wait(delay):
                    return
                with self.session_factory() as retry_session:
                    if not self._run_is_active(
                        retry_session, main_id, run_token
                    ):
                        return
                    retry_item = retry_session.get(DownloadItem, item_id)
                    if retry_item is not None:
                        retry_item.attempt_count += 1
                        retry_item.updated_at = utc_now()
                        retry_session.commit()
                        item.attempt_count = retry_item.attempt_count

        if text is None:
            self._mark_item_failed(
                main_id, item_id, last_error or "章节下载失败", run_token
            )
            return

        normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
        if not normalized:
            self._mark_item_failed(
                main_id, item_id, "章节正文为空", run_token
            )
            return

        with self.session_factory() as check_session:
            if not self._run_is_active(check_session, main_id, run_token):
                return

        relative_path = (
            Path("books") / str(book.id) / f"{item.sort_order:04d}.txt"
        )
        destination = (self.settings.content_root / relative_path).resolve()
        try:
            destination.relative_to(self.settings.content_root.resolve())
        except ValueError as exc:
            raise RuntimeError("章节文件路径越界") from exc
        _atomic_write_text(destination, normalized)
        size, word_count, digest = calculate_content_metadata(normalized)

        now = utc_now()
        with self.session_factory() as session:
            item = session.get(DownloadItem, item_id)
            main = session.get(DownloadMain, main_id)
            book = session.get(Book, main.book_id) if main and main.book_id else None
            if item is None or main is None or book is None:
                return
            if not self._run_is_active(session, main_id, run_token):
                return

            book_item = session.scalar(
                select(BookItem).where(
                    BookItem.book_id == book.id,
                    BookItem.item_source_url == item.content_url,
                )
            )
            if book_item is None:
                book_item = session.scalar(
                    select(BookItem).where(
                        BookItem.book_id == book.id,
                        BookItem.seq_no == item.sort_order,
                    )
                )
            if book_item is None:
                book_item = BookItem(
                    book_id=book.id,
                    seq_no=item.sort_order,
                    chapter_name=chapter_display_name(item),
                    content_path=relative_path.as_posix(),
                    item_source_url=item.content_url,
                    content_status="active",
                    content_size_bytes=size,
                    content_sha256=digest,
                    word_count=word_count,
                    created_at=now,
                    updated_at=now,
                )
                session.add(book_item)
                session.flush()
            else:
                book_item.seq_no = item.sort_order
                book_item.chapter_name = chapter_display_name(item)
                book_item.content_path = relative_path.as_posix()
                book_item.item_source_url = item.content_url
                book_item.content_status = "active"
                book_item.content_size_bytes = size
                book_item.content_sha256 = digest
                book_item.word_count = word_count
                book_item.updated_at = now

            item.download_progress = DownloadItemProgress.COMPLETED
            item.msg = "success"
            item.content_path = relative_path.as_posix()
            item.book_item_id = book_item.id
            item.finished_at = now
            item.updated_at = now
            main.processed_count += 1
            main.success_count += 1
            main.updated_at = now
            session.commit()

    def _mark_item_failed(
        self,
        main_id: int,
        item_id: int,
        message: str,
        run_token: str,
    ) -> None:
        now = utc_now()
        with self.session_factory() as session:
            item = session.get(DownloadItem, item_id)
            main = session.get(DownloadMain, main_id)
            if item is None or main is None:
                return
            if not self._run_is_active(session, main_id, run_token):
                return
            item.download_progress = DownloadItemProgress.FAILED
            item.msg = (message or "章节下载失败")[:2000]
            item.finished_at = now
            item.updated_at = now
            main.processed_count += 1
            main.failed_count += 1
            main.updated_at = now
            session.commit()

    def _finish_main(self, main_id: int, run_token: str) -> None:
        now = utc_now()
        with self.session_factory() as session:
            main = session.get(DownloadMain, main_id)
            if main is None:
                return
            if not self._run_is_active(session, main_id, run_token):
                return
            counts = dict(
                session.execute(
                    select(
                        DownloadItem.download_progress,
                        func.count(DownloadItem.id),
                    )
                    .where(DownloadItem.main_id == main_id)
                    .group_by(DownloadItem.download_progress)
                ).all()
            )
            success = counts.get(DownloadItemProgress.COMPLETED, 0)
            failed = counts.get(DownloadItemProgress.FAILED, 0)
            main.processed_count = success + failed
            main.success_count = success
            main.failed_count = failed
            main.finished_at = now
            main.updated_at = now
            if failed:
                main.download_progress = DownloadProgress.FAILED
                main.msg = f"{failed} 个章节下载失败"
            else:
                main.download_progress = DownloadProgress.COMPLETED
                main.msg = "success"
            if main.book_id:
                book = session.get(Book, main.book_id)
                if book is not None:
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
            session.commit()

    def _mark_main_failed(
        self, main_id: int, message: str, run_token: str
    ) -> None:
        with self.session_factory() as session:
            main = session.get(DownloadMain, main_id)
            if main is None:
                return
            if not self._run_is_active(session, main_id, run_token):
                return
            main.download_progress = DownloadProgress.FAILED
            main.msg = (message or "下载任务失败")[:2000]
            main.finished_at = utc_now()
            main.updated_at = utc_now()
            session.commit()
