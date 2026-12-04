from __future__ import annotations

import re
from pathlib import Path

from sqlalchemy import func, select, text

from app.models import (
    Book,
    BookItem,
    DownloadItem,
    DownloadItemProgress,
    DownloadMain,
    DownloadProgress,
)
from app.services.download_drafts import AnalysisDraft
from app.services.downloads import create_download_task
from app.services.integrity import check_integrity, fix_integrity
from app.services.scraper.base import AnalysisResult, AnalyzedChapter
from app.services.scraper.base import VerificationRequiredError


class FakeScraper:
    def __init__(self):
        self.chapters = [
            AnalyzedChapter(
                item_id=str(index),
                item_no="序章" if index == 1 else f"第{index - 1}章",
                item_name="开始" if index == 1 else f"章节{index - 1}",
                volume_name="第一卷",
                sort_order=index,
                content_url=(
                    f"https://18mh.net/novel_chapter/1118/{index}.html"
                ),
            )
            for index in range(1, 4)
        ]

    def analyze_url(
        self, url: str, preferred_strategy: str = None
    ) -> AnalysisResult:
        return AnalysisResult(
            title="女神堕落系统",
            url=url,
            final_url=url,
            adapter="18mh",
            chapters=self.chapters,
        )

    def fetch_chapter_text(
        self, url: str, preferred_strategy: str = None
    ) -> str:
        suffix = url.rsplit("/", 1)[-1].split(".")[0]
        return f"第 {suffix} 个来源章节的正文。\n\n第二段内容。"


class PartiallyFailingScraper(FakeScraper):
    def fetch_chapter_text(
        self, url: str, preferred_strategy: str = None
    ) -> str:
        if url.endswith("/2.html"):
            raise RuntimeError("模拟章节网络错误")
        return super().fetch_chapter_text(url, preferred_strategy)


class ChallengeScraper:
    def analyze_url(self, url: str, preferred_strategy: str = None):
        raise VerificationRequiredError(
            "目标站点要求 Cloudflare 安全验证"
        )


class RecordingSuccessfulScraper(FakeScraper):
    def __init__(self):
        super().__init__()
        self.calls = []

    def fetch_chapter_text(
        self, url: str, preferred_strategy: str = None
    ) -> str:
        self.calls.append(url)
        return super().fetch_chapter_text(url, preferred_strategy)


def _csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match is not None
    return match.group(1)


def _create_control_task(
    app_env,
    title: str,
    main_status: int,
    item_statuses: list[int],
):
    with app_env.session_factory() as session:
        main = DownloadMain(
            batch_id=f"control-{title}",
            title=title,
            url=f"https://example.test/{title}",
            chapter_count=len(item_statuses),
            processed_count=sum(
                1
                for status in item_statuses
                if status
                in {
                    DownloadItemProgress.COMPLETED,
                    DownloadItemProgress.FAILED,
                }
            ),
            success_count=item_statuses.count(
                DownloadItemProgress.COMPLETED
            ),
            failed_count=item_statuses.count(
                DownloadItemProgress.FAILED
            ),
            download_progress=main_status,
            msg="",
            run_token="old-run-token" if main_status == 1 else None,
        )
        session.add(main)
        session.flush()
        for index, status in enumerate(item_statuses, start=1):
            session.add(
                DownloadItem(
                    batch_id=main.batch_id,
                    main_id=main.id,
                    item_id=str(index),
                    item_no=f"第{index}章",
                    item_name=f"章节{index}",
                    sort_order=index,
                    content_url=f"https://example.test/{title}/{index}",
                    download_progress=status,
                    msg="",
                    attempt_count=2 if status == DownloadItemProgress.FAILED else 0,
                )
            )
        session.commit()
        return main.id


def test_analyze_start_and_worker_end_to_end(app_env):
    fake = FakeScraper()
    app_env.app.state.scraper = fake
    app_env.app.state.download_worker.scraper = fake

    analyze_response = app_env.client.post(
        "/downloads/analyze",
        data={
            "url": "https://18mh.net/novel/detail/1118",
            "access_level": "2",
        },
        follow_redirects=False,
    )
    assert analyze_response.status_code == 303
    analysis_url = analyze_response.headers["location"]

    first_page = app_env.client.get(analysis_url)
    second_page = app_env.client.get(f"{analysis_url}?page=2")
    assert first_page.status_code == 200
    assert "女神堕落系统" in first_page.text
    assert "第 <strong>1</strong> / 2 页" in first_page.text
    assert "第 <strong>2</strong> / 2 页" in second_page.text

    start_response = app_env.client.post(
        f"{analysis_url}/start",
        follow_redirects=False,
    )
    assert start_response.status_code == 303

    with app_env.session_factory() as session:
        main = session.scalar(select(DownloadMain))
        assert main is not None
        assert main.download_progress == DownloadProgress.NOT_STARTED
        assert main.access_level == 2
        assert main.chapter_count == 3
        assert len(session.scalars(select(DownloadItem)).all()) == 3

    processed = app_env.app.state.download_worker.run_once()
    assert processed is True

    with app_env.session_factory() as session:
        main = session.scalar(select(DownloadMain))
        book = session.scalar(
            select(Book).where(Book.source_url == main.url)
        )
        assert main is not None
        assert main.download_progress == DownloadProgress.COMPLETED
        assert main.msg == "success"
        assert main.processed_count == 3
        assert main.success_count == 3
        assert main.failed_count == 0
        assert book is not None
        assert main.book_id == book.id
        assert book.chapter_count == 3
        assert book.access_level == 2

        items = list(
            session.scalars(
                select(BookItem)
                .where(BookItem.book_id == book.id)
                .order_by(BookItem.seq_no)
            ).all()
        )
        download_items = list(
            session.scalars(
                select(DownloadItem).order_by(DownloadItem.sort_order)
            ).all()
        )
        assert len(items) == 3
        assert all(item.item_source_url for item in items)
        assert all(
            item.download_progress == DownloadItemProgress.COMPLETED
            for item in download_items
        )
        assert all(item.book_item_id for item in download_items)
        assert items[0].chapter_name == "序章 开始"

    detail = app_env.client.get(start_response.headers["location"])
    assert detail.status_code == 200
    assert "下载完成" in detail.text
    assert "查看已入库小说" in detail.text


def test_download_access_level_defaults_to_public(app_env):
    page = app_env.client.get("/downloads/new")
    assert page.status_code == 200
    assert 'name="access_level"' in page.text
    assert '<option value="0" selected>所有人可见</option>' in page.text

    invalid = app_env.client.post(
        "/downloads/analyze",
        data={
            "url": "https://18mh.net/novel/detail/1118",
            "access_level": "3",
        },
        follow_redirects=False,
    )
    assert invalid.status_code == 400
    assert "访问权限必须是" in invalid.text


def test_download_search_and_pagination(app_env):
    with app_env.session_factory() as session:
        for index in range(1, 4):
            draft = AnalysisDraft(
                analysis_id=f"{index:032x}",
                title=f"测试小说{index}",
                url=f"https://18mh.net/novel/detail/{index}",
                final_url=f"https://18mh.net/novel/detail/{index}",
                adapter="18mh",
                analyzed_at="2026-11-23T00:00:00+00:00",
                expires_at="2099-11-23T00:00:00+00:00",
                chapters=[
                    AnalyzedChapter(
                        item_id="1",
                        item_no="第1章",
                        item_name="开始",
                        volume_name="",
                        sort_order=1,
                        content_url=(
                            f"https://18mh.net/novel_chapter/{index}/1.html"
                        ),
                    )
                ],
            )
            create_download_task(session, draft)

    first_page = app_env.client.get("/downloads")
    second_page = app_env.client.get("/downloads?page=2")
    search_page = app_env.client.get("/downloads?q=测试小说2")
    assert "第 <strong>1</strong> / 2 页" in first_page.text
    assert "第 <strong>2</strong> / 2 页" in second_page.text
    assert "测试小说2" in search_page.text
    assert "测试小说1" not in search_page.text


def test_worker_records_partial_failure(app_env):
    fake = PartiallyFailingScraper()
    app_env.app.state.scraper = fake
    app_env.app.state.download_worker.scraper = fake

    analyze_response = app_env.client.post(
        "/downloads/analyze",
        data={"url": "https://18mh.net/novel/detail/1118"},
        follow_redirects=False,
    )
    analysis_url = analyze_response.headers["location"]
    start_response = app_env.client.post(
        f"{analysis_url}/start",
        follow_redirects=False,
    )
    assert start_response.status_code == 303

    assert app_env.app.state.download_worker.run_once() is True
    with app_env.session_factory() as session:
        main = session.scalar(select(DownloadMain))
        failed_item = session.scalar(
            select(DownloadItem).where(
                DownloadItem.content_url.endswith("/2.html")
            )
        )
        assert main is not None
        assert main.download_progress == DownloadProgress.FAILED
        assert main.success_count == 2
        assert main.failed_count == 1
        assert "1 个章节下载失败" in main.msg
        assert failed_item is not None
        assert failed_item.download_progress == DownloadItemProgress.FAILED
        assert "模拟章节网络错误" in failed_item.msg


def test_analysis_verification_error_is_readable(app_env):
    app_env.app.state.scraper = ChallengeScraper()
    response = app_env.client.post(
        "/downloads/analyze",
        data={
            "url": (
                "https://book.xbookcn.net/search/label/"
                "%E6%8A%A4%E5%A3%AB%E6%B7%AB%E6%A2%A6"
            )
        },
    )
    assert response.status_code == 423
    assert "Cloudflare 安全验证" in response.text
    assert "Internal Server Error" not in response.text


def test_pause_and_resume_operations(app_env):
    main_id = _create_control_task(
        app_env,
        "暂停测试",
        DownloadProgress.DOWNLOADING,
        [
            DownloadItemProgress.COMPLETED,
            DownloadItemProgress.DOWNLOADING,
            DownloadItemProgress.NOT_STARTED,
            DownloadItemProgress.FAILED,
        ],
    )
    page = app_env.client.get("/downloads")
    token = _csrf_token(page.text)
    assert "暂停" in page.text

    pause_response = app_env.client.post(
        f"/downloads/{main_id}/pause",
        data={"csrf_token": token, "return_page": 1, "return_q": ""},
        follow_redirects=False,
    )
    assert pause_response.status_code == 303
    assert "action=paused" in pause_response.headers["location"]

    with app_env.session_factory() as session:
        main = session.get(DownloadMain, main_id)
        assert main is not None
        assert main.download_progress == DownloadProgress.PAUSED

    paused_page = app_env.client.get("/downloads")
    assert "继续" in paused_page.text
    resume_response = app_env.client.post(
        f"/downloads/{main_id}/resume",
        data={"csrf_token": token, "return_page": 1, "return_q": ""},
        follow_redirects=False,
    )
    assert resume_response.status_code == 303
    assert "action=resumed" in resume_response.headers["location"]

    with app_env.session_factory() as session:
        main = session.get(DownloadMain, main_id)
        items = list(
            session.scalars(
                select(DownloadItem)
                .where(DownloadItem.main_id == main_id)
                .order_by(DownloadItem.sort_order)
            ).all()
        )
        assert main is not None
        assert main.download_progress == DownloadProgress.NOT_STARTED
        assert main.run_token is None
        assert [
            item.download_progress for item in items
        ] == [
            DownloadItemProgress.COMPLETED,
            DownloadItemProgress.NOT_STARTED,
            DownloadItemProgress.NOT_STARTED,
            DownloadItemProgress.FAILED,
        ]


def test_retry_resets_only_failed_or_unfinished_items(app_env):
    main_id = _create_control_task(
        app_env,
        "重试测试",
        DownloadProgress.FAILED,
        [
            DownloadItemProgress.COMPLETED,
            DownloadItemProgress.FAILED,
            DownloadItemProgress.NOT_STARTED,
            DownloadItemProgress.DOWNLOADING,
        ],
    )
    page = app_env.client.get("/downloads")
    token = _csrf_token(page.text)
    assert "重试" in page.text

    response = app_env.client.post(
        f"/downloads/{main_id}/retry",
        data={"csrf_token": token, "return_page": 1, "return_q": ""},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "action=retried" in response.headers["location"]

    with app_env.session_factory() as session:
        main = session.get(DownloadMain, main_id)
        items = list(
            session.scalars(
                select(DownloadItem)
                .where(DownloadItem.main_id == main_id)
                .order_by(DownloadItem.sort_order)
            ).all()
        )
        assert main is not None
        assert main.download_progress == DownloadProgress.NOT_STARTED
        assert main.processed_count == 1
        assert main.success_count == 1
        assert main.failed_count == 0
        assert main.run_token is None
        assert [
            item.download_progress for item in items
        ] == [
            DownloadItemProgress.COMPLETED,
            DownloadItemProgress.NOT_STARTED,
            DownloadItemProgress.NOT_STARTED,
            DownloadItemProgress.NOT_STARTED,
        ]
        assert items[1].attempt_count == 0

    invalid_csrf = app_env.client.post(
        f"/downloads/{main_id}/retry",
        data={"csrf_token": "invalid", "return_page": 1, "return_q": ""},
    )
    assert invalid_csrf.status_code == 403


def test_retry_skips_successful_chapters(app_env):
    failing_scraper = PartiallyFailingScraper()
    app_env.app.state.scraper = failing_scraper
    app_env.app.state.download_worker.scraper = failing_scraper
    analyze = app_env.client.post(
        "/downloads/analyze",
        data={"url": "https://18mh.net/novel/detail/1118"},
        follow_redirects=False,
    )
    start = app_env.client.post(
        f"{analyze.headers['location']}/start",
        follow_redirects=False,
    )
    assert start.status_code == 303
    assert app_env.app.state.download_worker.run_once() is True

    with app_env.session_factory() as session:
        main = session.scalar(select(DownloadMain))
        assert main is not None
        assert main.download_progress == DownloadProgress.FAILED
        completed_before = session.scalar(
            select(func.count(DownloadItem.id)).where(
                DownloadItem.download_progress
                == DownloadItemProgress.COMPLETED
            )
        )

    page = app_env.client.get("/downloads")
    token = _csrf_token(page.text)
    retry = app_env.client.post(
        f"/downloads/{main.id}/retry",
        data={"csrf_token": token, "return_page": 1, "return_q": ""},
        follow_redirects=False,
    )
    assert retry.status_code == 303

    successful = RecordingSuccessfulScraper()
    app_env.app.state.download_worker.scraper = successful
    assert app_env.app.state.download_worker.run_once() is True
    assert successful.calls == [
        "https://18mh.net/novel_chapter/1118/2.html"
    ]

    with app_env.session_factory() as session:
        main = session.get(DownloadMain, main.id)
        items = list(
            session.scalars(select(DownloadItem)).all()
        )
        assert main is not None
        assert main.download_progress == DownloadProgress.COMPLETED
        assert main.success_count == 3
        assert main.failed_count == 0
        assert completed_before == 2
        assert all(
            item.download_progress == DownloadItemProgress.COMPLETED
            for item in items
        )
        assert (
            session.scalar(
                select(func.count(BookItem.id)).where(
                    BookItem.book_id == main.book_id
                )
            )
            == 3
        )


def test_database_has_no_foreign_keys_and_integrity_check_finds_orphans(app_env):
    tables = [
        "author",
        "book",
        "book_item",
        "category",
        "book_category",
        "download_main",
        "download_item",
    ]
    with app_env.session_factory() as session:
        for table in tables:
            rows = session.execute(text(f"PRAGMA foreign_key_list('{table}')")).all()
            assert rows == [], f"{table} still has a foreign key"

        session.add(
            BookItem(
                book_id=999999,
                seq_no=1,
                chapter_name="孤儿章节",
                content_path="books/missing/0001.txt",
                content_status="active",
            )
        )
        session.commit()

        issues = check_integrity(session)
        assert any(issue.key == "book_item_book" for issue in issues)
        fix_integrity(session)
        assert not any(
            issue.key == "book_item_book" for issue in check_integrity(session)
        )

