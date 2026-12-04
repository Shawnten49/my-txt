from __future__ import annotations

import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.config import Settings
from app.models import (
    Author,
    Book,
    BookItem,
    DownloadItem,
    DownloadMain,
    DownloadProgress,
    book_category,
)
from app.services.lifecycle import BOOK_LIFECYCLE_LOCK
from app.services.pagination import Page


class ActiveDownloadError(Exception):
    pass


class UnsafeBookResourceError(Exception):
    pass


@dataclass
class DeleteBookResult:
    book_id: int
    book_name: str
    chapters: int
    files: int
    download_tasks: int
    missing_files: int = 0
    warnings: List[str] = field(default_factory=list)


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def list_management_books(
    session: Session,
    page: int,
    page_size: int,
    query: str = "",
) -> Page[Book]:
    conditions = []
    query = query.strip()
    if query:
        pattern = f"%{_escape_like(query)}%"
        conditions.append(
            or_(
                Book.display_name.ilike(pattern, escape="\\"),
                Book.name.ilike(pattern, escape="\\"),
                Book.source_url.ilike(pattern, escape="\\"),
                Author.name.ilike(pattern, escape="\\"),
            )
        )

    joined = select(Book).outerjoin(Author, Author.id == Book.author_id)
    count_statement = select(func.count(Book.id)).outerjoin(
        Author, Author.id == Book.author_id
    )
    if conditions:
        joined = joined.where(*conditions)
        count_statement = count_statement.where(*conditions)
    total = session.scalar(count_statement) or 0
    statement = (
        joined.options(
            joinedload(Book.author),
            selectinload(Book.categories),
        )
        .order_by(Book.updated_at.desc(), Book.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    items = list(session.scalars(statement).all())
    return Page(items=items, page=page, page_size=page_size, total=total)


def get_management_book(session: Session, book_id: int) -> Optional[Book]:
    return session.scalar(
        select(Book)
        .where(Book.id == book_id)
        .options(
            joinedload(Book.author),
            selectinload(Book.categories),
        )
    )


def update_book_access_level(
    session: Session,
    book_id: int,
    access_level: int,
) -> Book:
    if access_level not in {0, 1, 2}:
        raise ValueError("访问级别必须是 0、1 或 2")
    book = session.get(Book, book_id)
    if book is None:
        raise ValueError("小说不存在")
    book.access_level = access_level
    book.updated_at = utc_now()
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise
    session.refresh(book)
    return book


def list_management_chapters(
    session: Session,
    book_id: int,
    page: int,
    page_size: int,
    query: str = "",
) -> Page[BookItem]:
    conditions = [BookItem.book_id == book_id]
    query = query.strip()
    if query:
        pattern = f"%{_escape_like(query)}%"
        chapter_condition = or_(
            BookItem.chapter_name.ilike(pattern, escape="\\"),
            BookItem.item_source_url.ilike(pattern, escape="\\"),
            BookItem.content_path.ilike(pattern, escape="\\"),
        )
        if query.isdigit():
            chapter_condition = or_(
                chapter_condition,
                BookItem.seq_no == int(query),
            )
        conditions.append(chapter_condition)

    total = (
        session.scalar(
            select(func.count(BookItem.id)).where(*conditions)
        )
        or 0
    )
    items = list(
        session.scalars(
            select(BookItem)
            .where(*conditions)
            .order_by(BookItem.seq_no.asc(), BookItem.id.asc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return Page(items=items, page=page, page_size=page_size, total=total)


def delete_book_with_resources(
    session: Session,
    settings: Settings,
    book_id: int,
) -> Optional[DeleteBookResult]:
    with BOOK_LIFECYCLE_LOCK:
        return _delete_book_locked(session, settings, book_id)


def _delete_book_locked(
    session: Session,
    settings: Settings,
    book_id: int,
) -> Optional[DeleteBookResult]:
    book = session.get(Book, book_id)
    if book is None:
        return None

    active_download = session.scalar(
        select(DownloadMain.id)
        .where(
            DownloadMain.book_id == book_id,
            DownloadMain.download_progress.in_(
                [
                    DownloadProgress.NOT_STARTED,
                    DownloadProgress.DOWNLOADING,
                ]
            ),
        )
        .limit(1)
    )
    if active_download is not None:
        raise ActiveDownloadError(
            "该小说仍有关联的未完成下载任务，请等待任务完成后再删除"
        )

    chapters = list(
        session.scalars(
            select(BookItem).where(BookItem.book_id == book_id)
        ).all()
    )
    download_count = (
        session.scalar(
            select(func.count(DownloadMain.id)).where(
                DownloadMain.book_id == book_id
            )
        )
        or 0
    )

    resource_paths = _validated_resource_paths(
        settings=settings,
        chapters=chapters,
        cover_path=book.cover_path,
    )
    existing_paths = []
    missing_files = 0
    for path in resource_paths:
        if path.is_file():
            existing_paths.append(path)
        elif not path.exists():
            missing_files += 1

    quarantine_root = (
        settings.data_root
        / "trash"
        / "books"
        / f"{book_id}-{uuid.uuid4().hex}"
    )
    moved = []
    try:
        for source in existing_paths:
            relative = source.relative_to(settings.content_root.resolve())
            destination = quarantine_root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), str(destination))
            moved.append((source, destination))

        main_ids = select(DownloadMain.id).where(
            DownloadMain.book_id == book_id
        )
        item_ids = select(BookItem.id).where(BookItem.book_id == book_id)
        session.execute(
            delete(DownloadItem).where(
                or_(
                    DownloadItem.main_id.in_(main_ids),
                    DownloadItem.book_item_id.in_(item_ids),
                )
            )
        )
        session.execute(
            delete(DownloadMain).where(DownloadMain.book_id == book_id)
        )
        session.execute(
            delete(book_category).where(book_category.c.book_id == book_id)
        )
        session.execute(delete(BookItem).where(BookItem.book_id == book_id))
        session.execute(delete(Book).where(Book.id == book_id))
        session.commit()
    except Exception:
        session.rollback()
        restore_errors = []
        for source, destination in reversed(moved):
            try:
                source.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(destination), str(source))
            except OSError as restore_error:
                restore_errors.append(str(restore_error))
        if restore_errors:
            raise UnsafeBookResourceError(
                "删除失败，且部分资源恢复失败：" + "；".join(restore_errors)
            )
        raise

    warnings = []
    if quarantine_root.exists():
        try:
            shutil.rmtree(quarantine_root)
        except OSError as exc:
            warnings.append(f"隔离文件清理失败：{exc}")
    _remove_empty_directories(
        settings.content_root.resolve() / "books" / str(book_id)
    )
    if missing_files:
        warnings.append(f"{missing_files} 个章节文件原本已经不存在")

    return DeleteBookResult(
        book_id=book_id,
        book_name=book.display_name,
        chapters=len(chapters),
        files=len(existing_paths),
        download_tasks=download_count,
        missing_files=missing_files,
        warnings=warnings,
    )


def _validated_resource_paths(
    settings: Settings,
    chapters: List[BookItem],
    cover_path: Optional[str],
) -> List[Path]:
    root = settings.content_root.resolve()
    paths = []
    seen = set()
    raw_paths = [chapter.content_path for chapter in chapters]
    if cover_path:
        raw_paths.append(cover_path)

    for raw_path in raw_paths:
        relative = Path(raw_path)
        if relative.is_absolute() or ".." in relative.parts:
            raise UnsafeBookResourceError(
                f"拒绝删除非法资源路径：{raw_path}"
            )
        candidate = (root / relative).resolve()
        try:
            candidate.relative_to(root)
        except ValueError as exc:
            raise UnsafeBookResourceError(
                f"拒绝删除内容目录外的资源：{raw_path}"
            ) from exc
        if candidate not in seen:
            seen.add(candidate)
            paths.append(candidate)
    return paths


def _remove_empty_directories(start: Path) -> None:
    current = start
    while current.name:
        try:
            current.rmdir()
        except OSError:
            break
        if current.parent.name != "books":
            break
        current = current.parent
