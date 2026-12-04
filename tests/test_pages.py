from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from app.models import Author, Book, BookItem
from app.services.chapters import ContentPathError, read_chapter_text
from app.services.importer import import_library
from tests.conftest import write_chapter


def _import_reading_fixture(app_env, source_root: Path) -> int:
    book_dir = source_root / "阅读测试"
    write_chapter(book_dir, "1.开端.txt", "开头正文。")
    write_chapter(book_dir, "2.txt", "")
    write_chapter(
        book_dir,
        "3.终章.txt",
        "<script>alert('xss')</script>\n最后一段。",
    )

    with app_env.session_factory() as session:
        import_library(session, source_root, app_env.settings.content_root)
        book = session.scalar(select(Book).where(Book.name == "阅读测试"))
        assert book is not None
        return book.id


def test_home_detail_and_chapter_navigation(app_env, source_root: Path):
    book_id = _import_reading_fixture(app_env, source_root)

    home_response = app_env.client.get("/")
    assert home_response.status_code == 200
    assert "阅读测试" in home_response.text

    detail_response = app_env.client.get(f"/books/{book_id}")
    assert detail_response.status_code == 200
    assert "章节目录" in detail_response.text
    assert "暂无正文" in detail_response.text

    with app_env.session_factory() as session:
        items = list(
            session.scalars(
                select(BookItem)
                .where(BookItem.book_id == book_id)
                .order_by(BookItem.seq_no)
            ).all()
        )
    first_chapter, empty_chapter, last_chapter = items

    first_response = app_env.client.get(
        f"/books/{book_id}/chapters/{first_chapter.id}"
    )
    assert first_response.status_code == 200
    assert "已经是第一章" in first_response.text
    assert f"/books/{book_id}/chapters/{last_chapter.id}" in first_response.text
    assert "开头正文" in first_response.text

    empty_response = app_env.client.get(
        f"/books/{book_id}/chapters/{empty_chapter.id}"
    )
    assert empty_response.status_code == 200
    assert "本章暂无正文" in empty_response.text

    last_response = app_env.client.get(
        f"/books/{book_id}/chapters/{last_chapter.id}"
    )
    assert last_response.status_code == 200
    assert "已经是最后一章" in last_response.text
    assert f"/books/{book_id}/chapters/{first_chapter.id}" in last_response.text
    assert "<script>alert" not in last_response.text
    assert "&lt;script&gt;alert" in last_response.text


def test_home_pagination(app_env, source_root: Path):
    for index in range(3):
        write_chapter(
            source_root / f"小说{index + 1}",
            "1.第一章.txt",
            f"第 {index + 1} 本正文。",
        )
    with app_env.session_factory() as session:
        import_library(session, source_root, app_env.settings.content_root)

    first_page = app_env.client.get("/")
    second_page = app_env.client.get("/?page=2")
    assert first_page.status_code == 200
    assert second_page.status_code == 200
    assert "第 <strong>1</strong> / 2 页" in first_page.text
    assert "第 <strong>2</strong> / 2 页" in second_page.text
    assert 'aria-label="首页">首页</span>' in first_page.text
    assert 'aria-label="尾页">尾页</a>' in first_page.text
    assert 'aria-label="首页">首页</a>' in second_page.text
    assert 'aria-label="尾页">尾页</span>' in second_page.text

    assert "打开专属小说" not in first_page.text
    assert "打开专属小说" in second_page.text
    assert second_page.text.rfind('class="exclusive-card"') > (
        second_page.text.rfind('class="book-card"')
    )


def test_home_search_by_title_author_and_preserves_query(app_env):
    with app_env.session_factory() as session:
        author = Author(name="维克多·雨果")
        other_author = Author(name="其他作者")
        session.add(author)
        session.add(other_author)
        session.flush()
        books = [
            Book(
                name="巴黎圣母院",
                display_name="巴黎圣母院（插图版）",
                author_id=author.id,
                source_key="search-book-1",
                serial_status="complete",
                access_level=0,
            ),
            Book(
                name="悲惨世界",
                display_name="悲惨世界",
                author_id=author.id,
                source_key="search-book-2",
                serial_status="complete",
                access_level=0,
            ),
            Book(
                name="九三年",
                display_name="九三年",
                author_id=author.id,
                source_key="search-book-3",
                serial_status="complete",
                access_level=0,
            ),
            Book(
                name="百分比100%测试",
                display_name="百分比100%测试",
                author_id=other_author.id,
                source_key="search-book-4",
                serial_status="complete",
                access_level=0,
            ),
        ]
        session.add_all(books)
        session.commit()
        book_ids = [book.id for book in books]

    title_search = app_env.client.get("/?q=插图版")
    assert title_search.status_code == 200
    assert f"/books/{book_ids[0]}" in title_search.text
    assert f"/books/{book_ids[1]}" not in title_search.text
    assert 'value="插图版"' in title_search.text
    assert "条结果" in title_search.text

    author_first = app_env.client.get("/?q=雨果")
    author_second = app_env.client.get("/?q=雨果&page=2")
    assert author_first.status_code == 200
    assert author_second.status_code == 200
    assert "第 <strong>1</strong> / 2 页" in author_first.text
    assert "第 <strong>2</strong> / 2 页" in author_second.text
    assert "q=%E9%9B%A8%E6%9E%9C" in author_first.text
    assert f"/books/{book_ids[0]}" in author_first.text + author_second.text
    assert f"/books/{book_ids[1]}" in author_first.text + author_second.text
    assert f"/books/{book_ids[2]}" in author_first.text + author_second.text
    assert "打开专属小说" not in author_first.text

    literal_percent = app_env.client.get("/?q=%25")
    assert f"/books/{book_ids[3]}" in literal_percent.text
    assert f"/books/{book_ids[0]}" not in literal_percent.text


def test_catalog_pagination_and_chapter_404(app_env, source_root: Path):
    book_id = _import_reading_fixture(app_env, source_root)

    first_catalog_page = app_env.client.get(f"/books/{book_id}?chapter_page=1")
    second_catalog_page = app_env.client.get(f"/books/{book_id}?chapter_page=2")
    assert "第 <strong>1</strong> / 2 页" in first_catalog_page.text
    assert "第 <strong>2</strong> / 2 页" in second_catalog_page.text

    missing = app_env.client.get(f"/books/{book_id}/chapters/99999")
    assert missing.status_code == 404
    assert "这一页不在书里" in missing.text


def test_content_path_cannot_escape_root(app_env):
    item = BookItem(
        book_id=1,
        seq_no=1,
        chapter_name="非法路径",
        content_path="../secret.txt",
        content_status="active",
    )
    with pytest.raises(ContentPathError):
        read_chapter_text(app_env.settings, item)


def test_reader_api_and_continuous_mode(app_env, source_root: Path):
    book_id = _import_reading_fixture(app_env, source_root)
    with app_env.session_factory() as session:
        items = list(
            session.scalars(
                select(BookItem)
                .where(BookItem.book_id == book_id)
                .order_by(BookItem.seq_no)
            ).all()
        )
    first_chapter, empty_chapter, last_chapter = items

    first_payload = app_env.client.get(
        f"/api/books/{book_id}/chapters/{first_chapter.id}"
    )
    assert first_payload.status_code == 200
    first_data = first_payload.json()
    assert first_data["chapter"]["id"] == first_chapter.id
    assert first_data["chapter"]["paragraphs"] == ["开头正文。"]
    assert first_data["previous"] is None
    assert first_data["next"]["id"] == last_chapter.id

    empty_payload = app_env.client.get(
        f"/api/books/{book_id}/chapters/{empty_chapter.id}"
    ).json()
    assert empty_payload["chapter"]["content_status"] == "empty"
    assert empty_payload["chapter"]["paragraphs"] == []
    assert empty_payload["next"]["id"] == last_chapter.id

    last_payload = app_env.client.get(
        f"/api/books/{book_id}/chapters/{last_chapter.id}"
    ).json()
    assert last_payload["next"] is None

    missing_payload = app_env.client.get(
        f"/api/books/{book_id}/chapters/999999"
    )
    assert missing_payload.status_code == 404
    assert missing_payload.json()["error"] == "章节不存在"

    continuous = app_env.client.get(
        f"/books/{book_id}/chapters/{first_chapter.id}?mode=continuous"
    )
    assert continuous.status_code == 200
    assert "连续模式" in continuous.text
    assert 'data-reader-mode="continuous"' in continuous.text
    assert 'id="continuous-sentinel"' in continuous.text
    assert "/static/js/continuous-reader.js" in continuous.text
    assert f'data-next-chapter-id="{last_chapter.id}"' in continuous.text


def test_chapter_page_includes_eye_comfort_controls(app_env, source_root: Path):
    book_id = _import_reading_fixture(app_env, source_root)
    with app_env.session_factory() as session:
        chapter = session.scalar(
            select(BookItem)
            .where(BookItem.book_id == book_id)
            .order_by(BookItem.seq_no)
        )
    assert chapter is not None
    response = app_env.client.get(
        f"/books/{book_id}/chapters/{chapter.id}"
    )
    assert response.status_code == 200
    assert "/static/js/eye-comfort-init.js" in response.text
    assert "/static/js/eye-comfort.js" in response.text
    assert 'id="eye-comfort-dialog"' in response.text
    assert "柔和纸色" in response.text
    assert "夜间暖暗" in response.text
    assert "休息提醒" in response.text

