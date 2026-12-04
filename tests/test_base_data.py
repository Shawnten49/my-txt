from __future__ import annotations

import re

from sqlalchemy import func, select

from app.models import (
    Author,
    Book,
    BookAuthorAnalysisItem,
    BookAuthorAnalysisRun,
    BookAuthorAnalysisStatus,
    StandardBook,
)
from app.services.standard_books import normalize_title


def _csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match is not None
    return match.group(1)


def test_standard_books_seed_search_and_crud(app_env):
    page = app_env.client.get("/base-data/books")
    assert page.status_code == 200
    assert "基础数据管理" in page.text
    assert "第 <strong>1</strong>" in page.text

    search = app_env.client.get("/base-data/books?q=雨果")
    assert search.status_code == 200
    assert "维克多·雨果" in search.text

    new_form = app_env.client.get("/base-data/books/new")
    token = _csrf_token(new_form.text)
    create = app_env.client.post(
        "/base-data/books/new",
        data={
            "csrf_token": token,
            "title": "测试标准书（上下）",
            "original_title": "测试标准书（上下）",
            "country": "法",
            "author": "测试作者",
            "translator": "测试译者",
            "publish_time": "",
            "aliases": "测试别名",
            "notes": "",
            "enabled": "1",
        },
        follow_redirects=False,
    )
    assert create.status_code == 303
    with app_env.session_factory() as session:
        standard = session.scalar(
            select(StandardBook).where(StandardBook.title == "测试标准书")
        )
        assert standard is not None
        assert standard.title_key == "测试标准书"
        standard_id = standard.id

    edit_form = app_env.client.get(f"/base-data/books/{standard_id}/edit")
    token = _csrf_token(edit_form.text)
    update = app_env.client.post(
        f"/base-data/books/{standard_id}/edit",
        data={
            "csrf_token": token,
            "title": "测试标准书",
            "original_title": "测试标准书（上下）",
            "country": "英",
            "author": "修改作者",
            "translator": "修改译者",
            "publish_time": "2026",
            "aliases": "测试别名",
            "notes": "已修改",
            "enabled": "1",
        },
        follow_redirects=False,
    )
    assert update.status_code == 303
    with app_env.session_factory() as session:
        standard = session.get(StandardBook, standard_id)
        assert standard is not None
        assert standard.author == "修改作者"
        assert standard.country == "英"


def test_author_analysis_requires_review_before_save(app_env):
    with app_env.session_factory() as session:
        session.add_all(
            [
                Book(
                    name="简爱",
                    display_name="简爱",
                    author_id=0,
                    source_key="test-author-exact",
                    serial_status="unknown",
                ),
                Book(
                    name="完全不存在的书",
                    display_name="完全不存在的书",
                    author_id=0,
                    source_key="test-author-unmatched",
                    serial_status="unknown",
                ),
            ]
        )
        session.commit()

    page = app_env.client.get("/base-data/books")
    token = _csrf_token(page.text)
    start = app_env.client.post(
        "/base-data/author-analysis/start",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    assert start.status_code == 303
    run_id = int(start.headers["location"].rsplit("/", 1)[-1])
    assert app_env.app.state.author_analysis_worker.run_once() is True

    with app_env.session_factory() as session:
        run = session.get(BookAuthorAnalysisRun, run_id)
        items = list(
            session.scalars(
                select(BookAuthorAnalysisItem).where(
                    BookAuthorAnalysisItem.run_id == run_id
                )
            ).all()
        )
        exact = next(item for item in items if item.original_book_name == "简爱")
        unmatched = next(
            item for item in items if item.original_book_name == "完全不存在的书"
        )
        assert run is not None
        assert run.status == BookAuthorAnalysisStatus.AWAITING_REVIEW
        assert exact.match_type == "exact"
        assert exact.matched_author == "夏洛蒂·勃朗特"
        assert exact.selected is True
        assert unmatched.standard_book_id is None
        exact_id = exact.id
        book_id = exact.book_id

    result = app_env.client.get(f"/base-data/author-analysis/{run_id}")
    assert result.status_code == 200
    assert "确认并保存" in result.text
    confirm = app_env.client.post(
        f"/base-data/author-analysis/{run_id}/confirm",
        data={
            "csrf_token": token,
            "analysis_item_ids": [str(exact_id)],
        },
        follow_redirects=False,
    )
    assert confirm.status_code == 303
    assert app_env.app.state.author_analysis_worker.run_once() is True

    with app_env.session_factory() as session:
        run = session.get(BookAuthorAnalysisRun, run_id)
        book = session.get(Book, book_id)
        author = session.scalar(
            select(Author).where(Author.name == "夏洛蒂·勃朗特")
        )
        assert run is not None
        assert run.status == BookAuthorAnalysisStatus.COMPLETED
        assert run.saved_count == 1
        assert book is not None
        assert book.author_id != 0
        assert author is not None
        assert book.author_id == author.id


def test_title_normalization_ignores_parentheses_and_separators():
    assert normalize_title("大卫·科波菲尔（上下）") == normalize_title(
        "大卫.科波菲尔"
    )
    assert normalize_title("童年·在人间·我的大学") == normalize_title(
        "童年 在人间 我的大学"
    )
    assert normalize_title("简·爱") == normalize_title("简.爱")

