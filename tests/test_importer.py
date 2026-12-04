from __future__ import annotations

from pathlib import Path

from sqlalchemy import func, select

from app.db import create_database_engine, create_session_factory, init_database
from app.models import Book, BookItem
from app.services.importer import import_library
from tests.conftest import write_chapter


def test_import_library_is_idempotent_and_preserves_empty_chapters(tmp_path: Path):
    source = tmp_path / "source"
    source.mkdir()
    write_chapter(source / "测试小说", "1.开端.txt", "第一章正文。\n\n第二段。")
    write_chapter(source / "测试小说", "2.txt", "")
    write_chapter(source / "另一本", "10.后记.txt", "终章内容。")
    (source / "测试小说" / ".DS_Store").write_bytes(b"ignored")

    engine = create_database_engine(f"sqlite:///{tmp_path / 'library.db'}")
    init_database(engine)
    session_factory = create_session_factory(engine)

    with session_factory() as session:
        first_report = import_library(session, source, tmp_path / "content")

    assert first_report.books_created == 2
    assert first_report.chapters_created == 3
    assert first_report.empty_chapters == 1

    with session_factory() as session:
        assert session.scalar(select(func.count(Book.id))) == 2
        assert session.scalar(select(func.count(BookItem.id))) == 3
        empty_item = session.scalar(
            select(BookItem).where(BookItem.content_status == "empty")
        )
        assert empty_item is not None
        assert empty_item.chapter_name == "第2章"
        assert (tmp_path / "content" / empty_item.content_path).exists()

        second_report = import_library(session, source, tmp_path / "content")

    assert second_report.books_created == 0
    assert second_report.books_updated == 2
    assert second_report.chapters_created == 0
    assert second_report.chapters_updated == 3

    with session_factory() as session:
        assert session.scalar(select(func.count(Book.id))) == 2
        assert session.scalar(select(func.count(BookItem.id))) == 3

    engine.dispose()


def test_import_rejects_duplicate_chapter_sequence(tmp_path: Path):
    source = tmp_path / "source"
    write_chapter(source / "重复章节", "1.开端.txt", "一")
    write_chapter(source / "重复章节", "1.另一章.txt", "二")

    engine = create_database_engine(f"sqlite:///{tmp_path / 'duplicate.db'}")
    init_database(engine)
    session_factory = create_session_factory(engine)

    try:
        with session_factory() as session:
            try:
                import_library(session, source, tmp_path / "content")
            except ValueError as exc:
                assert "重复章节序号" in str(exc)
            else:
                raise AssertionError("重复章节序号应导致导入失败")
    finally:
        engine.dispose()

