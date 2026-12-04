from __future__ import annotations

import re
from pathlib import Path

from sqlalchemy import func, select

from app.models import (
    Book,
    BookItem,
    DownloadItem,
    DownloadItemProgress,
    DownloadMain,
    DownloadProgress,
    book_category,
)
from app.services.importer import import_library
from tests.conftest import write_chapter


def _csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match is not None
    return match.group(1)


def _import_books(app_env, source_root: Path) -> int:
    for index in range(1, 4):
        write_chapter(
            source_root / f"管理小说{index}",
            "1.第一章.txt",
            f"第{index}本正文。",
        )
        write_chapter(
            source_root / f"管理小说{index}",
            "2.第二章.txt",
            f"第{index}本第二章。",
        )
    with app_env.session_factory() as session:
        import_library(session, source_root, app_env.settings.content_root)
        book = session.scalar(
            select(Book).where(Book.name == "管理小说2")
        )
        assert book is not None
        return book.id


def test_management_lists_search_and_chapter_details(app_env, source_root: Path):
    book_id = _import_books(app_env, source_root)

    first_page = app_env.client.get("/manage/books")
    second_page = app_env.client.get("/manage/books?page=2")
    search_page = app_env.client.get("/manage/books?q=管理小说2")
    assert first_page.status_code == 200
    assert "小说管理" in first_page.text
    assert "删除全部" in first_page.text
    assert 'id="delete-book-dialog"' in first_page.text
    assert "/static/js/book-management.js" in first_page.text
    assert "第 <strong>1</strong> / 2 页" in first_page.text
    assert "第 <strong>2</strong> / 2 页" in second_page.text
    assert "管理小说2" in search_page.text
    assert "管理小说1" not in search_page.text

    with app_env.session_factory() as session:
        book = session.get(Book, book_id)
        chapters = list(
            session.scalars(
                select(BookItem).where(BookItem.book_id == book_id)
            ).all()
        )
    assert book is not None
    assert len(chapters) == 2

    detail = app_env.client.get(f"/manage/books/{book_id}")
    detail_search = app_env.client.get(
        f"/manage/books/{book_id}?q=第二章"
    )
    assert detail.status_code == 200
    assert "章节管理" in detail.text
    assert "打开阅读页" in detail.text
    assert "第二章" in detail_search.text
    assert "第一章" not in detail_search.text


def test_delete_book_removes_data_tasks_and_txt_files(app_env, source_root: Path):
    book_id = _import_books(app_env, source_root)
    with app_env.session_factory() as session:
        book = session.get(Book, book_id)
        items = list(
            session.scalars(
                select(BookItem).where(BookItem.book_id == book_id)
            ).all()
        )
        assert book is not None
        content_paths = [
            app_env.settings.content_root / item.content_path for item in items
        ]
        assert all(path.exists() for path in content_paths)
        main = DownloadMain(
            batch_id="delete-task-batch",
            title=book.display_name,
            url="https://example.test/book",
            chapter_count=2,
            processed_count=2,
            success_count=2,
            failed_count=0,
            download_progress=DownloadProgress.COMPLETED,
            msg="success",
            book_id=book_id,
        )
        session.add(main)
        session.flush()
        session.add(
            DownloadItem(
                batch_id=main.batch_id,
                main_id=main.id,
                item_id="1",
                item_no="第1章",
                item_name="第一章",
                sort_order=1,
                content_url="https://example.test/chapter/1",
                download_progress=DownloadItemProgress.COMPLETED,
                msg="success",
                book_item_id=items[0].id,
            )
        )
        session.commit()

    page = app_env.client.get("/manage/books")
    token = _csrf_token(page.text)
    response = app_env.client.post(
        f"/manage/books/{book_id}/delete",
        data={
            "csrf_token": token,
            "return_page": 1,
            "return_q": "",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "deleted=1" in response.headers["location"]

    with app_env.session_factory() as session:
        assert session.get(Book, book_id) is None
        assert (
            session.scalar(
                select(func.count(BookItem.id)).where(
                    BookItem.book_id == book_id
                )
            )
            == 0
        )
        assert (
            session.scalar(
                select(func.count(book_category.c.id)).where(
                    book_category.c.book_id == book_id
                )
            )
            == 0
        )
        assert (
            session.scalar(
                select(func.count(DownloadMain.id)).where(
                    DownloadMain.book_id == book_id
                )
            )
            == 0
        )
        assert session.scalar(select(func.count(DownloadItem.id))) == 0

    assert all(not path.exists() for path in content_paths)
    assert not (
        app_env.settings.content_root / "books" / str(book_id)
    ).exists()


def test_delete_blocks_active_download_and_requires_csrf(
    app_env, source_root: Path
):
    book_id = _import_books(app_env, source_root)
    with app_env.session_factory() as session:
        session.add(
            DownloadMain(
                batch_id="active-delete-task",
                title="管理小说2",
                url="https://example.test/active",
                chapter_count=2,
                download_progress=DownloadProgress.DOWNLOADING,
                book_id=book_id,
            )
        )
        session.commit()

    page = app_env.client.get("/manage/books")
    token = _csrf_token(page.text)
    active_response = app_env.client.post(
        f"/manage/books/{book_id}/delete",
        data={"csrf_token": token, "return_page": 1, "return_q": ""},
        follow_redirects=False,
    )
    assert active_response.status_code == 303
    assert "error=active_download" in active_response.headers["location"]

    with app_env.session_factory() as session:
        assert session.get(Book, book_id) is not None

    invalid_csrf = app_env.client.post(
        f"/manage/books/{book_id}/delete",
        data={"csrf_token": "wrong-token", "return_page": 1, "return_q": ""},
    )
    assert invalid_csrf.status_code == 403


def test_delete_rejects_unsafe_resource_path(app_env, source_root: Path):
    book_id = _import_books(app_env, source_root)
    with app_env.session_factory() as session:
        item = session.scalar(
            select(BookItem)
            .where(BookItem.book_id == book_id)
            .order_by(BookItem.seq_no)
        )
        assert item is not None
        item.content_path = "../../outside.txt"
        session.commit()

    page = app_env.client.get("/manage/books")
    token = _csrf_token(page.text)
    response = app_env.client.post(
        f"/manage/books/{book_id}/delete",
        data={"csrf_token": token, "return_page": 1, "return_q": ""},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "error=unsafe_resource" in response.headers["location"]

    with app_env.session_factory() as session:
        assert session.get(Book, book_id) is not None

