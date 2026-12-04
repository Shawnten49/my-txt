from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from math import ceil
from typing import Dict, List, Optional

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session, joinedload

from app.models import (
    DownloadItem,
    DownloadItemProgress,
    DownloadMain,
    DownloadProgress,
)
from app.services.download_drafts import AnalysisDraft
from app.services.lifecycle import BOOK_LIFECYCLE_LOCK
from app.services.pagination import Page


DOWNLOAD_STATUS_LABELS: Dict[int, str] = {
    DownloadProgress.NOT_STARTED: "未开始",
    DownloadProgress.DOWNLOADING: "下载中",
    DownloadProgress.COMPLETED: "下载完成",
    DownloadProgress.PAUSED: "暂停",
    DownloadProgress.TERMINATED: "终止",
    DownloadProgress.FAILED: "失败",
}

DOWNLOAD_ITEM_STATUS_LABELS: Dict[int, str] = {
    DownloadItemProgress.NOT_STARTED: "未开始",
    DownloadItemProgress.DOWNLOADING: "下载中",
    DownloadItemProgress.COMPLETED: "下载完成",
    DownloadItemProgress.FAILED: "下载失败",
}


class DuplicateDownloadError(Exception):
    def __init__(self, existing_main_id: int):
        super().__init__("相同来源已经有活动下载任务")
        self.existing_main_id = existing_main_id


class DownloadControlError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass
class DownloadControlResult:
    message: str
    affected_chapters: int = 0


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def build_batch_id() -> str:
    timestamp = utc_now().strftime("%Y%m%d%H%M%S")
    return f"{timestamp}-{uuid.uuid4().hex[:10]}"


def list_download_tasks(
    session: Session, page: int, page_size: int, query: str = ""
) -> Page[DownloadMain]:
    conditions = []
    query = query.strip()
    if query:
        pattern = f"%{_escape_like(query)}%"
        conditions.append(
            or_(
                DownloadMain.title.ilike(pattern, escape="\\"),
                DownloadMain.url.ilike(pattern, escape="\\"),
                DownloadMain.batch_id.ilike(pattern, escape="\\"),
            )
        )

    count_statement = select(func.count(DownloadMain.id))
    statement = select(DownloadMain).options(joinedload(DownloadMain.book))
    if conditions:
        count_statement = count_statement.where(*conditions)
        statement = statement.where(*conditions)
    total = session.scalar(count_statement) or 0
    statement = (
        statement.order_by(DownloadMain.created_at.desc(), DownloadMain.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    items = list(session.scalars(statement).all())
    return Page(items=items, page=page, page_size=page_size, total=total)


def get_download_task(
    session: Session, main_id: int
) -> Optional[DownloadMain]:
    return session.scalar(
        select(DownloadMain)
        .where(DownloadMain.id == main_id)
        .options(joinedload(DownloadMain.book))
    )


def list_download_items(
    session: Session, main_id: int, page: int, page_size: int
) -> Page[DownloadItem]:
    total = (
        session.scalar(
            select(func.count(DownloadItem.id)).where(
                DownloadItem.main_id == main_id
            )
        )
        or 0
    )
    items = list(
        session.scalars(
            select(DownloadItem)
            .where(DownloadItem.main_id == main_id)
            .order_by(DownloadItem.sort_order.asc(), DownloadItem.id.asc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return Page(items=items, page=page, page_size=page_size, total=total)


def create_download_task(session: Session, draft: AnalysisDraft) -> DownloadMain:
    with BOOK_LIFECYCLE_LOCK:
        return _create_download_task_locked(session, draft)


def _create_download_task_locked(
    session: Session, draft: AnalysisDraft
) -> DownloadMain:
    existing_analysis = session.scalar(
        select(DownloadMain).where(DownloadMain.analysis_id == draft.analysis_id)
    )
    if existing_analysis is not None:
        raise DuplicateDownloadError(existing_analysis.id)

    existing_active = session.scalar(
        select(DownloadMain)
        .where(
            DownloadMain.url == draft.url,
            DownloadMain.download_progress.in_(
                [
                    DownloadProgress.NOT_STARTED,
                    DownloadProgress.DOWNLOADING,
                    DownloadProgress.PAUSED,
                ]
            ),
        )
        .order_by(DownloadMain.id.desc())
    )
    if existing_active is not None:
        raise DuplicateDownloadError(existing_active.id)

    if not draft.chapters:
        raise ValueError("分析结果中没有章节，不能创建下载任务")

    now = utc_now()
    main = DownloadMain(
        batch_id=build_batch_id(),
        analysis_id=draft.analysis_id,
        access_level=draft.access_level,
        source_adapter=draft.adapter,
        parser_version=draft.parser_version,
        entry_kind=draft.entry_kind,
        title=draft.title,
        url=draft.url,
        chapter_count=len(draft.chapters),
        processed_count=0,
        success_count=0,
        failed_count=0,
        download_progress=DownloadProgress.NOT_STARTED,
        msg="",
        book_id=None,
        worker_id=None,
        started_at=None,
        finished_at=None,
        created_at=now,
        updated_at=now,
    )
    session.add(main)
    try:
        session.flush()
        session.add_all(
            [
                DownloadItem(
                    batch_id=main.batch_id,
                    main_id=main.id,
                    item_id=chapter.item_id,
                    item_no=chapter.item_no,
                    item_name=chapter.item_name or None,
                    volume_name=chapter.volume_name or None,
                    source_adapter=draft.adapter,
                    item_published_at=_parse_datetime(
                        chapter.published_at
                    ),
                    sort_order=chapter.sort_order,
                    content_url=chapter.content_url,
                    download_progress=DownloadItemProgress.NOT_STARTED,
                    msg="",
                    content_path=None,
                    book_item_id=None,
                    attempt_count=0,
                    started_at=None,
                    finished_at=None,
                    created_at=now,
                    updated_at=now,
                )
                for chapter in draft.chapters
            ]
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    session.refresh(main)
    return main


def delete_download_task(session: Session, main_id: int) -> None:
    main = session.get(DownloadMain, main_id)
    if main is None:
        return
    if main.download_progress == DownloadProgress.DOWNLOADING:
        raise ValueError("下载中的任务不能直接删除")
    try:
        session.execute(delete(DownloadItem).where(DownloadItem.main_id == main_id))
        session.delete(main)
        session.commit()
    except Exception:
        session.rollback()
        raise


def pause_download_task(
    session: Session, main_id: int
) -> DownloadControlResult:
    with BOOK_LIFECYCLE_LOCK:
        main = session.get(DownloadMain, main_id)
        if main is None:
            raise DownloadControlError("not_found", "下载任务不存在")
        if main.download_progress == DownloadProgress.PAUSED:
            return DownloadControlResult("任务已经暂停")
        if main.download_progress != DownloadProgress.DOWNLOADING:
            raise DownloadControlError(
                "invalid_state",
                "只有正在下载的任务可以暂停",
            )

        now = utc_now()
        result = session.execute(
            update(DownloadMain)
            .where(
                DownloadMain.id == main_id,
                DownloadMain.download_progress == DownloadProgress.DOWNLOADING,
            )
            .values(
                download_progress=DownloadProgress.PAUSED,
                msg="paused by user",
                updated_at=now,
            )
        )
        session.commit()
        if result.rowcount != 1:
            current = session.get(DownloadMain, main_id)
            if current and current.download_progress == DownloadProgress.PAUSED:
                return DownloadControlResult("任务已经暂停")
            raise DownloadControlError(
                "invalid_state", "任务状态已经变化，请刷新后重试"
            )
        return DownloadControlResult(
            "暂停请求已提交，当前章节可能仍在保存"
        )


def resume_download_task(
    session: Session, main_id: int
) -> DownloadControlResult:
    with BOOK_LIFECYCLE_LOCK:
        main = session.get(DownloadMain, main_id)
        if main is None:
            raise DownloadControlError("not_found", "下载任务不存在")
        if main.download_progress in {
            DownloadProgress.NOT_STARTED,
            DownloadProgress.DOWNLOADING,
        }:
            return DownloadControlResult("任务已经继续")
        if main.download_progress != DownloadProgress.PAUSED:
            raise DownloadControlError(
                "invalid_state",
                "只有暂停的任务可以继续",
            )

        now = utc_now()
        try:
            interrupted = session.execute(
                update(DownloadItem)
                .where(
                    DownloadItem.main_id == main_id,
                    DownloadItem.download_progress
                    == DownloadItemProgress.DOWNLOADING,
                )
                .values(
                    download_progress=DownloadItemProgress.NOT_STARTED,
                    msg="",
                    started_at=None,
                    updated_at=now,
                )
            )
            changed = session.execute(
                update(DownloadMain)
                .where(
                    DownloadMain.id == main_id,
                    DownloadMain.download_progress == DownloadProgress.PAUSED,
                )
                .values(
                    download_progress=DownloadProgress.NOT_STARTED,
                    worker_id=None,
                    run_token=None,
                    finished_at=None,
                    msg="queued after resume",
                    updated_at=now,
                )
            )
            session.commit()
        except Exception:
            session.rollback()
            raise
        if changed.rowcount != 1:
            raise DownloadControlError(
                "invalid_state", "任务状态已经变化，请刷新后重试"
            )
        return DownloadControlResult(
            "任务已重新进入下载队列",
            affected_chapters=interrupted.rowcount,
        )


def retry_download_task(
    session: Session, main_id: int
) -> DownloadControlResult:
    with BOOK_LIFECYCLE_LOCK:
        main = session.get(DownloadMain, main_id)
        if main is None:
            raise DownloadControlError("not_found", "下载任务不存在")
        if main.download_progress in {
            DownloadProgress.NOT_STARTED,
            DownloadProgress.DOWNLOADING,
        }:
            return DownloadControlResult("任务已经重新进入下载队列")
        if main.download_progress != DownloadProgress.FAILED:
            raise DownloadControlError(
                "invalid_state",
                "只有失败的任务可以重试",
            )

        completed_count = (
            session.scalar(
                select(func.count(DownloadItem.id)).where(
                    DownloadItem.main_id == main_id,
                    DownloadItem.download_progress
                    == DownloadItemProgress.COMPLETED,
                )
            )
            or 0
        )
        retryable_count = (
            session.scalar(
                select(func.count(DownloadItem.id)).where(
                    DownloadItem.main_id == main_id,
                    DownloadItem.download_progress.in_(
                        [
                            DownloadItemProgress.NOT_STARTED,
                            DownloadItemProgress.DOWNLOADING,
                            DownloadItemProgress.FAILED,
                        ]
                    ),
                )
            )
            or 0
        )
        if retryable_count == 0:
            raise DownloadControlError(
                "nothing_to_retry", "没有需要重试的章节"
            )

        now = utc_now()
        try:
            reset = session.execute(
                update(DownloadItem)
                .where(
                    DownloadItem.main_id == main_id,
                    DownloadItem.download_progress.in_(
                        [
                            DownloadItemProgress.NOT_STARTED,
                            DownloadItemProgress.DOWNLOADING,
                            DownloadItemProgress.FAILED,
                        ]
                    ),
                )
                .values(
                    download_progress=DownloadItemProgress.NOT_STARTED,
                    msg="",
                    attempt_count=0,
                    started_at=None,
                    finished_at=None,
                    updated_at=now,
                )
            )
            changed = session.execute(
                update(DownloadMain)
                .where(
                    DownloadMain.id == main_id,
                    DownloadMain.download_progress == DownloadProgress.FAILED,
                )
                .values(
                    download_progress=DownloadProgress.NOT_STARTED,
                    processed_count=completed_count,
                    success_count=completed_count,
                    failed_count=0,
                    worker_id=None,
                    run_token=None,
                    finished_at=None,
                    msg="queued for retry",
                    updated_at=now,
                )
            )
            session.commit()
        except Exception:
            session.rollback()
            raise
        if changed.rowcount != 1:
            raise DownloadControlError(
                "invalid_state", "任务状态已经变化，请刷新后重试"
            )
        return DownloadControlResult(
            f"已重新排队 {reset.rowcount} 个章节，"
            f"成功的 {completed_count} 个章节将跳过",
            affected_chapters=reset.rowcount,
        )


def progress_percent(main: DownloadMain) -> int:
    if main.chapter_count <= 0:
        return 0
    return min(100, ceil(main.processed_count * 100 / main.chapter_count))


def status_label(value: int) -> str:
    return DOWNLOAD_STATUS_LABELS.get(value, "未知")


def item_status_label(value: int) -> str:
    return DOWNLOAD_ITEM_STATUS_LABELS.get(value, "未知")


def _parse_datetime(value: str) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        return parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed

