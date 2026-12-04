from __future__ import annotations

import difflib
import logging
import threading
import uuid
from dataclasses import dataclass
from typing import List, Optional

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.models import (
    Author,
    Book,
    BookAuthorAnalysisItem,
    BookAuthorAnalysisRun,
    BookAuthorAnalysisStatus,
    StandardBook,
    utc_now,
)
from app.services.standard_books import (
    alias_values,
    normalize_person_name,
    normalize_title,
)


logger = logging.getLogger(__name__)


class AuthorAnalysisError(Exception):
    pass


@dataclass(frozen=True)
class StandardMatch:
    standard: Optional[StandardBook]
    match_type: str
    confidence: float


def create_author_analysis_run(session: Session) -> BookAuthorAnalysisRun:
    total = (
        session.scalar(
            select(func.count(Book.id)).where(Book.author_id == 0)
        )
        or 0
    )
    now = utc_now()
    run = BookAuthorAnalysisRun(
        batch_id="author-match-" + uuid.uuid4().hex,
        status=BookAuthorAnalysisStatus.QUEUED,
        progress=0,
        total_books=total,
        matched_count=0,
        suggested_count=0,
        unmatched_count=0,
        saved_count=0,
        failed_count=0,
        error_msg="",
        run_token=None,
        started_at=None,
        completed_at=None,
        created_at=now,
        updated_at=now,
    )
    session.add(run)
    session.commit()
    session.refresh(run)
    return run


def get_author_analysis_run(
    session: Session, run_id: int
) -> Optional[BookAuthorAnalysisRun]:
    return session.get(BookAuthorAnalysisRun, run_id)


def list_author_analysis_items(
    session: Session, run_id: int
) -> List[BookAuthorAnalysisItem]:
    return list(
        session.scalars(
            select(BookAuthorAnalysisItem)
            .where(BookAuthorAnalysisItem.run_id == run_id)
            .order_by(
                BookAuthorAnalysisItem.match_type,
                BookAuthorAnalysisItem.original_book_name,
            )
        ).all()
    )


class AuthorAnalysisWorker:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        settings: Settings,
    ):
        self.session_factory = session_factory
        self.settings = settings
        self.worker_id = uuid.uuid4().hex
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self.recover()
        self._thread = threading.Thread(
            target=self._run,
            name="book-author-analysis-worker",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=12)

    def recover(self) -> None:
        with self.session_factory() as session:
            session.execute(
                update(BookAuthorAnalysisRun)
                .where(
                    BookAuthorAnalysisRun.status
                    == BookAuthorAnalysisStatus.ANALYZING
                )
                .values(
                    status=BookAuthorAnalysisStatus.QUEUED,
                    run_token=None,
                    error_msg="服务重启后恢复分析",
                    updated_at=utc_now(),
                )
            )
            session.execute(
                update(BookAuthorAnalysisRun)
                .where(
                    BookAuthorAnalysisRun.status
                    == BookAuthorAnalysisStatus.APPLYING
                )
                .values(
                    status=BookAuthorAnalysisStatus.AWAITING_REVIEW,
                    run_token=None,
                    error_msg="服务重启后恢复审核状态",
                    updated_at=utc_now(),
                )
            )
            session.commit()

    def _run(self) -> None:
        while not self._stop_event.is_set():
            if not self.run_once():
                self._stop_event.wait(
                    self.settings.author_analysis_poll_seconds
                )

    def run_once(self) -> bool:
        queued_id = self._claim(
            BookAuthorAnalysisStatus.QUEUED,
            BookAuthorAnalysisStatus.ANALYZING,
        )
        if queued_id is not None:
            with self.session_factory() as session:
                self._analyze(session, queued_id)
            return True

        apply_id = self._find_status(BookAuthorAnalysisStatus.APPLYING)
        if apply_id is not None:
            with self.session_factory() as session:
                self._apply(session, apply_id)
            return True
        return False

    def _find_status(self, status: int) -> Optional[int]:
        with self.session_factory() as session:
            return session.scalar(
                select(BookAuthorAnalysisRun.id)
                .where(BookAuthorAnalysisRun.status == status)
                .order_by(BookAuthorAnalysisRun.id)
                .limit(1)
            )

    def _claim(self, source_status: int, target_status: int) -> Optional[int]:
        with self.session_factory() as session:
            for _attempt in range(5):
                run_id = session.scalar(
                    select(BookAuthorAnalysisRun.id)
                    .where(BookAuthorAnalysisRun.status == source_status)
                    .order_by(BookAuthorAnalysisRun.id)
                    .limit(1)
                )
                if run_id is None:
                    return None
                changed = session.execute(
                    update(BookAuthorAnalysisRun)
                    .where(
                        BookAuthorAnalysisRun.id == run_id,
                        BookAuthorAnalysisRun.status == source_status,
                    )
                    .values(
                        status=target_status,
                        run_token=uuid.uuid4().hex,
                        started_at=utc_now(),
                        updated_at=utc_now(),
                        error_msg="",
                    )
                )
                session.commit()
                if changed.rowcount == 1:
                    return run_id
        return None

    def _analyze(self, session: Session, run_id: int) -> None:
        run = session.get(BookAuthorAnalysisRun, run_id)
        if run is None:
            return
        try:
            books = list(
                session.scalars(
                    select(Book)
                    .where(Book.author_id == 0)
                    .order_by(Book.id)
                ).all()
            )
            standards = list(
                session.scalars(
                    select(StandardBook)
                    .where(StandardBook.enabled.is_(True))
                    .order_by(StandardBook.sort_order, StandardBook.id)
                ).all()
            )
            session.execute(
                delete(BookAuthorAnalysisItem).where(
                    BookAuthorAnalysisItem.run_id == run_id
                )
            )
            run.total_books = len(books)
            run.matched_count = 0
            run.suggested_count = 0
            run.unmatched_count = 0

            for index, book in enumerate(books, start=1):
                match = self._match_book(book, standards)
                if match.match_type == "exact":
                    run.matched_count += 1
                elif match.match_type in {"fuzzy", "ambiguous"}:
                    run.suggested_count += 1
                else:
                    run.unmatched_count += 1
                now = utc_now()
                standard = match.standard
                session.add(
                    BookAuthorAnalysisItem(
                        run_id=run_id,
                        book_id=book.id,
                        standard_book_id=standard.id if standard else None,
                        original_book_name=book.display_name,
                        standard_title=standard.title if standard else "",
                        matched_author=standard.author if standard else "",
                        country=standard.country if standard else "",
                        translator=standard.translator if standard else "",
                        match_type=match.match_type,
                        confidence=match.confidence,
                        selected=match.match_type == "exact"
                        or (
                            match.match_type == "fuzzy"
                            and match.confidence >= 0.92
                        ),
                        review_status=0,
                        saved_author_id=None,
                        error_msg="",
                        created_at=now,
                        updated_at=now,
                    )
                )
                run.progress = int(index * 100 / max(1, len(books)))
                run.updated_at = now
                session.commit()

            run.status = BookAuthorAnalysisStatus.AWAITING_REVIEW
            run.progress = 100
            run.completed_at = None
            run.updated_at = utc_now()
            session.commit()
        except Exception as exc:
            session.rollback()
            run = session.get(BookAuthorAnalysisRun, run_id)
            if run is not None:
                run.status = BookAuthorAnalysisStatus.FAILED
                run.error_msg = str(exc)[:4000]
                run.updated_at = utc_now()
                session.commit()

    def _match_book(
        self, book: Book, standards: List[StandardBook]
    ) -> StandardMatch:
        keys = {
            normalize_title(book.display_name),
            normalize_title(book.name),
        }
        keys.discard("")
        exact = []
        for standard in standards:
            standard_keys = {standard.title_key}
            standard_keys.update(
                normalize_title(alias)
                for alias in alias_values(standard.aliases)
            )
            if keys & standard_keys:
                exact.append(standard)
        if len(exact) == 1:
            return StandardMatch(exact[0], "exact", 1.0)
        if len(exact) > 1:
            return StandardMatch(exact[0], "ambiguous", 0.99)

        title = book.display_name or book.name
        best_standard = None
        best_score = 0.0
        for standard in standards:
            score = difflib.SequenceMatcher(
                None,
                normalize_title(title),
                standard.title_key,
            ).ratio()
            if score > best_score:
                best_score = score
                best_standard = standard
        if best_standard is not None and best_score >= 0.80:
            return StandardMatch(best_standard, "fuzzy", best_score)
        return StandardMatch(None, "unmatched", best_score)

    def _apply(self, session: Session, run_id: int) -> None:
        run = session.get(BookAuthorAnalysisRun, run_id)
        if run is None:
            return
        items = list(
            session.scalars(
                select(BookAuthorAnalysisItem).where(
                    BookAuthorAnalysisItem.run_id == run_id,
                    BookAuthorAnalysisItem.selected.is_(True),
                    BookAuthorAnalysisItem.review_status == 0,
                )
            ).all()
        )
        saved = 0
        failed = 0
        for item in items:
            try:
                book = session.get(Book, item.book_id)
                standard = (
                    session.get(StandardBook, item.standard_book_id)
                    if item.standard_book_id
                    else None
                )
                if book is None:
                    raise ValueError("小说不存在")
                if book.author_id != 0:
                    raise ValueError("小说已经被人工补充作者")
                if standard is None or not standard.author.strip():
                    raise ValueError("标准清单没有有效作者")
                author = self._find_or_create_author(
                    session, standard.author.strip()
                )
                book.author_id = author.id
                book.updated_at = utc_now()
                item.review_status = 1
                item.saved_author_id = author.id
                item.error_msg = ""
                item.updated_at = utc_now()
                session.commit()
                saved += 1
            except Exception as exc:
                session.rollback()
                item = session.get(BookAuthorAnalysisItem, item.id)
                if item is not None:
                    item.review_status = 2
                    item.error_msg = str(exc)[:2000]
                    item.updated_at = utc_now()
                    session.commit()
                failed += 1

        run = session.get(BookAuthorAnalysisRun, run_id)
        if run is None:
            return
        run.saved_count = saved
        run.failed_count = failed
        run.progress = 100
        run.completed_at = utc_now()
        run.updated_at = utc_now()
        if failed == 0:
            run.status = BookAuthorAnalysisStatus.COMPLETED
        else:
            run.status = BookAuthorAnalysisStatus.PARTIAL
            run.error_msg = f"{failed} 本小说保存失败"
        session.commit()

    def _find_or_create_author(
        self, session: Session, author_name: str
    ) -> Author:
        normalized = normalize_person_name(author_name)
        for author in session.scalars(select(Author)).all():
            if normalize_person_name(author.name) == normalized:
                return author
        now = utc_now()
        author = Author(
            name=author_name,
            bio=None,
            avatar_path=None,
            created_at=now,
            updated_at=now,
        )
        session.add(author)
        session.flush()
        return author

