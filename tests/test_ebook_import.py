from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

from ebooklib import epub
import mobi
from sqlalchemy import select

from app.models import (
    Book,
    BookItem,
    EbookImport,
    EbookImportBook,
    EbookImportItem,
    EbookImportStatus,
)
from app.services.ebook_import.epub_parser import (
    _extract_toc_groups,
    _split_html_by_targets,
    _TocTarget,
    parse_epub,
)
from app.services.ebook_import.mobi_converter import convert_mobi_to_epub


def _csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match is not None
    return match.group(1)


def _upload_txt(app_env, filename: str, content: str):
    page = app_env.client.get("/ebooks/import/new")
    token = _csrf_token(page.text)
    response = app_env.client.post(
        "/ebooks/import/upload",
        data={"csrf_token": token},
        files={
            "ebook_file": (
                filename,
                content.encode("utf-8"),
                "text/plain",
            )
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    return response, token


def test_ebook_import_txt_multi_book_end_to_end(app_env):
    text = """书名：第一本书
作者：作者甲
第一章 开始
第一本第一章内容。
第二章 继续
第一本第二章内容。

书名：第二本书
作者：作者乙
第一章 新的开始
第二本第一章内容。
第二章 新的故事
第二本第二章内容。
"""
    upload, token = _upload_txt(app_env, "合并小说.txt", text)
    job_id = int(upload.headers["location"].rsplit("/", 1)[-1])

    job_page = app_env.client.get(upload.headers["location"])
    assert job_page.status_code == 200
    assert "开始预分析" in job_page.text
    analyze = app_env.client.post(
        f"/ebooks/import/{job_id}/analyze",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    assert analyze.status_code == 303
    assert app_env.app.state.ebook_import_worker.run_once() is True

    with app_env.session_factory() as session:
        job = session.get(EbookImport, job_id)
        candidates = list(
            session.scalars(
                select(EbookImportBook)
                .where(EbookImportBook.import_id == job_id)
                .order_by(EbookImportBook.candidate_index)
            ).all()
        )
        assert job is not None
        assert job.status == EbookImportStatus.AWAITING_CONFIRMATION
        assert len(candidates) == 2
        assert [book.display_title for book in candidates] == [
            "第一本书",
            "第二本书",
        ]
        assert all(book.chapter_count == 2 for book in candidates)
        candidate_ids = [book.id for book in candidates]

    with app_env.session_factory() as session:
        candidate = session.get(EbookImportBook, candidate_ids[0])
        assert candidate is not None
        candidate.author_name = "不应被采纳的作者"
        session.commit()

    preview = app_env.client.get(f"/ebooks/import/{job_id}")
    assert preview.status_code == 200
    assert "确认导入内容" in preview.text
    assert "重新预分析" in preview.text
    assert "第一本书" in preview.text
    assert "第二本书" in preview.text

    generate = app_env.client.post(
        f"/ebooks/import/{job_id}/generate",
        data={
            "csrf_token": token,
            "selected_book_ids": [str(value) for value in candidate_ids],
            f"title_{candidate_ids[0]}": "导入书籍一",
            f"title_{candidate_ids[1]}": "导入书籍二",
        },
        follow_redirects=False,
    )
    assert generate.status_code == 303
    assert app_env.app.state.ebook_import_worker.run_once() is True

    with app_env.session_factory() as session:
        job = session.get(EbookImport, job_id)
        books = list(
            session.scalars(select(Book).order_by(Book.id)).all()
        )
        items = list(session.scalars(select(BookItem)).all())
        assert job is not None
        assert job.status == EbookImportStatus.COMPLETED
        assert len(books) == 2
        assert [book.display_name for book in books] == [
            "导入书籍一",
            "导入书籍二",
        ]
        assert all(book.author_id == 0 for book in books)
        assert len(items) == 4
        for item in items:
            assert (app_env.settings.content_root / item.content_path).is_file()

    duplicate, _ = _upload_txt(app_env, "重复.txt", text)
    duplicate_id = int(duplicate.headers["location"].rsplit("/", 1)[-1])
    assert duplicate_id == job_id


def test_ebook_upload_rejects_unsupported_format(app_env):
    page = app_env.client.get("/ebooks/import/new")
    token = _csrf_token(page.text)
    response = app_env.client.post(
        "/ebooks/import/upload",
        data={"csrf_token": token},
        files={"ebook_file": ("book.pdf", b"%PDF", "application/pdf")},
    )
    assert response.status_code == 400
    assert "仅支持" in response.text


def test_parse_epub_metadata_and_chapters(tmp_path: Path):
    book = epub.EpubBook()
    book.set_identifier("test-epub-1")
    book.set_title("EPUB 测试书")
    book.set_language("zh-CN")
    book.add_author("EPUB 作者")

    chapter1 = epub.EpubHtml(
        title="第一章 起点",
        file_name="chap_01.xhtml",
        lang="zh-CN",
    )
    chapter1.content = "<h1>第一章 起点</h1><p>第一章正文。</p>"
    chapter2 = epub.EpubHtml(
        title="第二章 继续",
        file_name="chap_02.xhtml",
        lang="zh-CN",
    )
    chapter2.content = "<h1>第二章 继续</h1><p>第二章正文。</p>"
    nav = epub.EpubNav()
    book.add_item(chapter1)
    book.add_item(chapter2)
    book.add_item(nav)
    book.toc = (chapter1, chapter2)
    book.spine = [chapter1, chapter2, "nav"]
    path = tmp_path / "sample.epub"
    epub.write_epub(str(path), book)

    parsed = parse_epub(path)
    assert len(parsed.books) == 1
    parsed_book = parsed.books[0]
    assert parsed_book.title == "EPUB 测试书"
    assert parsed_book.author_name == ""
    assert len(parsed_book.chapters) == 2
    assert parsed_book.chapters[0].title == "第一章 起点"
    assert "第一章正文" in parsed_book.chapters[0].text


def test_parse_epub_uses_top_level_sections_as_books(tmp_path: Path):
    book = epub.EpubBook()
    book.set_identifier("multi-book-test")
    book.set_title("合集")
    book.set_language("zh-CN")
    book.add_author("合集作者")

    first_a = epub.EpubHtml(title="第一章", file_name="book1_1.xhtml")
    first_a.content = "<p>傲慢与偏见第一章正文。</p>"
    first_b = epub.EpubHtml(title="第二章", file_name="book1_2.xhtml")
    first_b.content = "<p>傲慢与偏见第二章正文。</p>"
    second_a = epub.EpubHtml(title="第一章", file_name="book2_1.xhtml")
    second_a.content = "<p>呼啸山庄第一章正文。</p>"
    second_b = epub.EpubHtml(title="第二章", file_name="book2_2.xhtml")
    second_b.content = "<p>呼啸山庄第二章正文。</p>"
    for item in (first_a, first_b, second_a, second_b):
        book.add_item(item)
    nav = epub.EpubNav()
    book.add_item(nav)
    section1 = epub.Section("傲慢与偏见")
    section2 = epub.Section("呼啸山庄")
    book.toc = (
        (section1, (first_a, first_b)),
        (section2, (second_a, second_b)),
    )
    book.spine = [first_a, first_b, second_a, second_b, "nav"]
    path = tmp_path / "collection.epub"
    epub.write_epub(str(path), book)

    parsed = parse_epub(path)
    assert [item.title for item in parsed.books] == [
        "傲慢与偏见",
        "呼啸山庄",
    ]
    assert [len(item.chapters) for item in parsed.books] == [2, 2]
    assert parsed.books[0].chapters[0].text == "傲慢与偏见第一章正文。"


def test_mobi_converter_falls_back_to_python_extractor(
    app_env, tmp_path: Path, monkeypatch
):
    source = tmp_path / "source.mobi"
    source.write_bytes(b"BOOKMOBI")
    extracted_dir = tmp_path / "mobi-temp"
    extracted_dir.mkdir()
    extracted_epub = extracted_dir / "converted.epub"
    extracted_epub.write_bytes(b"PK\x03\x04epub")

    monkeypatch.setattr(
        mobi,
        "extract",
        lambda _source: (str(extracted_dir), str(extracted_epub)),
    )
    output, error = convert_mobi_to_epub(
        source,
        tmp_path / "workspace",
        app_env.settings,
    )
    assert output.is_file()
    assert output.name == "converted.epub"
    assert error == ""
    assert not extracted_dir.exists()


def test_epub_multilevel_same_page_titles_are_merged_and_split():
    section = SimpleNamespace(
        title="米开朗琪罗传",
        href="part.html#parent",
    )
    child = SimpleNamespace(title="序篇", href="part.html#child")
    sibling = SimpleNamespace(title="上篇：斗争", href="part.html#sibling")
    ending = SimpleNamespace(title="结束语", href="part.html#ending")
    book = SimpleNamespace(title="名人传", href="root.html")
    groups = _extract_toc_groups(
        [
            (book, [(section, [child, sibling, ending])]),
            (
                SimpleNamespace(title="另一本", href="another-root.html"),
                [SimpleNamespace(title="章节", href="another.html")],
            ),
        ]
    )
    targets = groups[0].targets
    assert [target.title for target in targets] == [
        "米开朗琪罗传-序篇",
        "上篇：斗争",
        "结束语",
    ]

    html = """
    <html><body>
      <h2 id="parent">米开朗琪罗传</h2>
      <h3 id="child">序篇</h3>
      <p>序篇正文。</p>
      <h3 id="sibling">上篇：斗争</h3>
      <p>上篇正文。</p>
      <h3 id="ending">结束语</h3>
      <p>结束语正文。</p>
    </body></html>
    """
    segments, warnings = _split_html_by_targets(html, targets)
    assert warnings == []
    first = segments[targets[0].order]
    second = segments[targets[1].order]
    third = segments[targets[2].order]
    assert first.title == "米开朗琪罗传-序篇"
    assert first.text == "序篇正文。"
    assert second.text == "上篇正文。"
    assert third.text == "结束语正文。"


def test_missing_fragment_falls_back_to_footnote_normalized_heading():
    target = _TocTarget(
        title="第五十一章 皮拉姆斯和西斯贝[1]",
        href="part0164.html#missing-anchor",
        doc_path="part0164.html",
        fragment="missing-anchor",
        order=1,
    )
    html = """
    <html><body>
      <h1 id="calibre_pb_0">第五十一章 皮拉姆斯和西斯贝 [1]</h1>
      <p>完整正文。</p>
    </body></html>
    """
    segments, warnings = _split_html_by_targets(html, [target])
    assert warnings == []
    assert segments[1].text == "完整正文。"

