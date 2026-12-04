from __future__ import annotations

from dataclasses import dataclass
from typing import List

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.models import (
    Author,
    Book,
    BookItem,
    Category,
    DownloadItem,
    DownloadMain,
    EbookImport,
    EbookImportBook,
    EbookImportItem,
    BookAuthorAnalysisItem,
    BookAuthorAnalysisRun,
    StandardBook,
    book_category,
)


@dataclass(frozen=True)
class IntegrityIssue:
    key: str
    message: str
    count: int


def check_integrity(session: Session) -> List[IntegrityIssue]:
    checks = [
        (
            "book_author",
            "小说引用了不存在的作者",
            select(Book.id)
            .outerjoin(Author, Author.id == Book.author_id)
            .where(Author.id.is_(None)),
        ),
        (
            "book_item_book",
            "章节引用了不存在的小说",
            select(BookItem.id)
            .outerjoin(Book, Book.id == BookItem.book_id)
            .where(Book.id.is_(None)),
        ),
        (
            "book_category_book",
            "分类关联引用了不存在的小说",
            select(book_category.c.id)
            .outerjoin(Book, Book.id == book_category.c.book_id)
            .where(Book.id.is_(None)),
        ),
        (
            "book_category_category",
            "分类关联引用了不存在的分类",
            select(book_category.c.id)
            .outerjoin(Category, Category.id == book_category.c.category_id)
            .where(Category.id.is_(None)),
        ),
        (
            "download_item_main",
            "下载章节引用了不存在的主任务",
            select(DownloadItem.id)
            .outerjoin(DownloadMain, DownloadMain.id == DownloadItem.main_id)
            .where(DownloadMain.id.is_(None)),
        ),
        (
            "download_main_book",
            "下载任务引用了不存在的小说",
            select(DownloadMain.id)
            .outerjoin(Book, Book.id == DownloadMain.book_id)
            .where(DownloadMain.book_id.is_not(None), Book.id.is_(None)),
        ),
        (
            "download_item_book_item",
            "下载章节引用了不存在的小说章节",
            select(DownloadItem.id)
            .outerjoin(BookItem, BookItem.id == DownloadItem.book_item_id)
            .where(
                DownloadItem.book_item_id.is_not(None),
                BookItem.id.is_(None),
            ),
        ),
        (
            "ebook_import_book_import",
            "电子书候选书引用了不存在的导入任务",
            select(EbookImportBook.id)
            .outerjoin(EbookImport, EbookImport.id == EbookImportBook.import_id)
            .where(EbookImport.id.is_(None)),
        ),
        (
            "ebook_import_item_book",
            "电子书章节引用了不存在的候选书",
            select(EbookImportItem.id)
            .outerjoin(
                EbookImportBook,
                EbookImportBook.id == EbookImportItem.import_book_id,
            )
            .where(EbookImportBook.id.is_(None)),
        ),
        (
            "ebook_import_book_generated",
            "电子书候选书引用了不存在的小说",
            select(EbookImportBook.id)
            .outerjoin(Book, Book.id == EbookImportBook.generated_book_id)
            .where(
                EbookImportBook.generated_book_id.is_not(None),
                Book.id.is_(None),
            ),
        ),
        (
            "author_analysis_item_run",
            "作者分析明细引用了不存在的分析任务",
            select(BookAuthorAnalysisItem.id)
            .outerjoin(
                BookAuthorAnalysisRun,
                BookAuthorAnalysisRun.id == BookAuthorAnalysisItem.run_id,
            )
            .where(BookAuthorAnalysisRun.id.is_(None)),
        ),
        (
            "author_analysis_item_book",
            "作者分析明细引用了不存在的小说",
            select(BookAuthorAnalysisItem.id)
            .outerjoin(Book, Book.id == BookAuthorAnalysisItem.book_id)
            .where(Book.id.is_(None)),
        ),
        (
            "author_analysis_item_standard",
            "作者分析明细引用了不存在的标准书籍",
            select(BookAuthorAnalysisItem.id)
            .outerjoin(
                StandardBook,
                StandardBook.id == BookAuthorAnalysisItem.standard_book_id,
            )
            .where(
                BookAuthorAnalysisItem.standard_book_id.is_not(None),
                StandardBook.id.is_(None),
            ),
        ),
    ]
    issues = []
    for key, message, statement in checks:
        count = len(session.scalars(statement).all())
        if count:
            issues.append(IntegrityIssue(key=key, message=message, count=count))
    return issues


def fix_integrity(session: Session) -> None:
    missing_authors = select(Book.id).outerjoin(
        Author, Author.id == Book.author_id
    ).where(Author.id.is_(None))
    session.execute(
        update(Book)
        .where(Book.id.in_(missing_authors))
        .values(author_id=0)
    )

    missing_books = select(BookItem.id).outerjoin(
        Book, Book.id == BookItem.book_id
    ).where(Book.id.is_(None))
    session.execute(delete(BookItem).where(BookItem.id.in_(missing_books)))

    bad_book_links = select(book_category.c.id).outerjoin(
        Book, Book.id == book_category.c.book_id
    ).where(Book.id.is_(None))
    bad_category_links = select(book_category.c.id).outerjoin(
        Category, Category.id == book_category.c.category_id
    ).where(Category.id.is_(None))
    session.execute(
        delete(book_category).where(
            book_category.c.id.in_(bad_book_links)
            | book_category.c.id.in_(bad_category_links)
        )
    )

    missing_main = select(DownloadItem.id).outerjoin(
        DownloadMain, DownloadMain.id == DownloadItem.main_id
    ).where(DownloadMain.id.is_(None))
    session.execute(
        delete(DownloadItem).where(DownloadItem.id.in_(missing_main))
    )

    missing_download_books = select(DownloadMain.id).outerjoin(
        Book, Book.id == DownloadMain.book_id
    ).where(DownloadMain.book_id.is_not(None), Book.id.is_(None))
    session.execute(
        update(DownloadMain)
        .where(DownloadMain.id.in_(missing_download_books))
        .values(book_id=None)
    )

    missing_download_items = select(DownloadItem.id).outerjoin(
        BookItem, BookItem.id == DownloadItem.book_item_id
    ).where(
        DownloadItem.book_item_id.is_not(None),
        BookItem.id.is_(None),
    )
    session.execute(
        update(DownloadItem)
        .where(DownloadItem.id.in_(missing_download_items))
        .values(book_item_id=None)
    )
    missing_import_books = select(EbookImportBook.id).outerjoin(
        EbookImport, EbookImport.id == EbookImportBook.import_id
    ).where(EbookImport.id.is_(None))
    missing_import_book_ids = list(
        session.scalars(missing_import_books).all()
    )
    if missing_import_book_ids:
        session.execute(
            delete(EbookImportItem).where(
                EbookImportItem.import_book_id.in_(
                    missing_import_book_ids
                )
            )
        )
        session.execute(
            delete(EbookImportBook).where(
                EbookImportBook.id.in_(missing_import_book_ids)
            )
        )
    missing_import_items = select(EbookImportItem.id).outerjoin(
        EbookImportBook,
        EbookImportBook.id == EbookImportItem.import_book_id,
    ).where(EbookImportBook.id.is_(None))
    session.execute(
        delete(EbookImportItem).where(
            EbookImportItem.id.in_(missing_import_items)
        )
    )
    missing_generated_books = select(EbookImportBook.id).outerjoin(
        Book, Book.id == EbookImportBook.generated_book_id
    ).where(
        EbookImportBook.generated_book_id.is_not(None),
        Book.id.is_(None),
    )
    session.execute(
        update(EbookImportBook)
        .where(EbookImportBook.id.in_(missing_generated_books))
        .values(generated_book_id=None)
    )
    missing_analysis_runs = select(BookAuthorAnalysisItem.id).outerjoin(
        BookAuthorAnalysisRun,
        BookAuthorAnalysisRun.id == BookAuthorAnalysisItem.run_id,
    ).where(BookAuthorAnalysisRun.id.is_(None))
    missing_analysis_books = select(BookAuthorAnalysisItem.id).outerjoin(
        Book, Book.id == BookAuthorAnalysisItem.book_id
    ).where(Book.id.is_(None))
    session.execute(
        delete(BookAuthorAnalysisItem).where(
            BookAuthorAnalysisItem.id.in_(missing_analysis_runs)
            | BookAuthorAnalysisItem.id.in_(missing_analysis_books)
        )
    )
    missing_standard = select(BookAuthorAnalysisItem.id).outerjoin(
        StandardBook,
        StandardBook.id == BookAuthorAnalysisItem.standard_book_id,
    ).where(
        BookAuthorAnalysisItem.standard_book_id.is_not(None),
        StandardBook.id.is_(None),
    )
    session.execute(
        update(BookAuthorAnalysisItem)
        .where(BookAuthorAnalysisItem.id.in_(missing_standard))
        .values(standard_book_id=None)
    )
    session.commit()
