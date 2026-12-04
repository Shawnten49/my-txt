from __future__ import annotations

from datetime import timedelta
from typing import Any, Dict, Optional
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.auth import (
    can_view_book,
    current_account,
    require_admin,
)
from app.models import Book, BookItem
from app.services.books import get_book_with_categories, list_books
from app.services.chapters import (
    get_reader_chapter_payload,
    list_book_chapters,
)
from app.services.downloads import (
    item_status_label,
    progress_percent,
    status_label,
)


router = APIRouter()


def _pagination_extra_query(query: str) -> str:
    if not query:
        return ""
    return f"&{urlencode({'q': query})}"


def _templates(request: Request):
    return request.app.state.templates


def _template_response(
    request: Request,
    name: str,
    context: Dict[str, Any],
    status_code: int = 200,
):
    return _templates(request).TemplateResponse(
        request=request,
        name=name,
        context={"request": request, **context},
        status_code=status_code,
    )


def _chapter_display_name(item: BookItem) -> str:
    if item.item_source_url:
        return item.chapter_name
    fallback = f"第{item.seq_no}章"
    if not item.chapter_name or item.chapter_name == fallback:
        return fallback
    return f"{fallback} · {item.chapter_name}"


def _format_datetime(value) -> str:
    if value is None:
        return "未知"
    shanghai_time = value + timedelta(hours=8)
    return shanghai_time.strftime("%Y-%m-%d %H:%M")


def _chapter_summary(item: Optional[BookItem]):
    if item is None:
        return None
    return {
        "id": item.id,
        "seq_no": item.seq_no,
        "title": _chapter_display_name(item),
    }


def _register_template_helpers(templates) -> None:
    templates.env.filters["local_datetime"] = _format_datetime
    templates.env.filters["chapter_display"] = _chapter_display_name
    templates.env.filters["download_status"] = status_label
    templates.env.filters["download_item_status"] = item_status_label
    templates.env.filters["download_percent"] = progress_percent


@router.get("/", response_class=HTMLResponse, name="home")
def home(
    request: Request,
    page: int = Query(1, ge=1),
    q: str = Query("", max_length=100),
    db: Session = Depends(get_db),
):
    settings = request.app.state.settings
    account = current_account(request)
    search_query = q.strip()
    levels = [0] if account is None else [0, 1]
    pagination = list_books(
        db,
        page=page,
        page_size=settings.novels_page_size,
        access_levels=levels,
        query=search_query,
    )
    exclusive_count = 0
    if account is not None and account.role == "admin":
        exclusive_count = (
            db.scalar(
                select(func.count(Book.id)).where(Book.access_level == 2)
            )
            or 0
        )
    return _template_response(
        request,
        "home.html",
        {
            "page_title": (
                f"搜索“{search_query}” · 我的小说书架"
                if search_query
                else "我的小说书架"
            ),
            "books": pagination.items,
            "pagination": pagination,
            "is_admin": bool(account and account.role == "admin"),
            "exclusive_count": exclusive_count,
            "search_query": search_query,
            "pagination_extra_query": _pagination_extra_query(search_query),
        },
    )


@router.get("/books/{book_id}", response_class=HTMLResponse, name="book_detail")
def book_detail(
    request: Request,
    book_id: int,
    chapter_page: int = Query(1, ge=1),
    db: Session = Depends(get_db),
):
    settings = request.app.state.settings
    book = get_book_with_categories(db, book_id)
    if book is None or not can_view_book(book, current_account(request)):
        raise HTTPException(status_code=404, detail="小说不存在")

    pagination = list_book_chapters(
        db,
        book_id=book.id,
        page=chapter_page,
        page_size=settings.chapters_page_size,
    )
    return _template_response(
        request,
        "book_detail.html",
        {
            "page_title": f"{book.display_name} · 目录",
            "book": book,
            "chapters": pagination.items,
            "pagination": pagination,
        },
    )


@router.get(
    "/books/{book_id}/chapters/{chapter_id}",
    response_class=HTMLResponse,
    name="chapter_reader",
)
def chapter_reader(
    request: Request,
    book_id: int,
    chapter_id: int,
    mode: str = Query("single"),
    db: Session = Depends(get_db),
):
    settings = request.app.state.settings
    payload = get_reader_chapter_payload(
        db,
        settings,
        book_id=book_id,
        chapter_id=chapter_id,
    )
    if payload is None:
        raise HTTPException(status_code=404, detail="章节不存在")
    chapter = payload["chapter"]
    if not can_view_book(payload["book"], current_account(request)):
        raise HTTPException(status_code=404, detail="章节不存在")
    content_error = payload["content_error"]
    reader_mode = "continuous" if mode == "continuous" else "single"

    return _template_response(
        request,
        "chapter.html",
        {
            "page_title": (
                f"{_chapter_display_name(chapter)} · {chapter.book.display_name}"
            ),
            "book": chapter.book,
            "chapter": chapter,
            "chapter_title": _chapter_display_name(chapter),
            "previous_chapter": payload["previous_chapter"],
            "next_chapter": payload["next_chapter"],
            "catalog_page": payload["catalog_page"],
            "paragraphs": payload["paragraphs"],
            "content_error": content_error,
            "reader_mode": reader_mode,
        },
        status_code=404 if content_error and chapter.content_status != "empty" else 200,
    )


@router.get(
    "/api/books/{book_id}/chapters/{chapter_id}",
    name="chapter_reader_api",
)
def chapter_reader_api(
    request: Request,
    book_id: int,
    chapter_id: int,
    db: Session = Depends(get_db),
):
    settings = request.app.state.settings
    payload = get_reader_chapter_payload(
        db,
        settings,
        book_id=book_id,
        chapter_id=chapter_id,
    )
    if payload is None:
        return JSONResponse(
            {"error": "章节不存在"},
            status_code=404,
            headers={"Cache-Control": "no-store"},
        )

    chapter = payload["chapter"]
    if not can_view_book(payload["book"], current_account(request)):
        return JSONResponse(
            {"error": "章节不存在"},
            status_code=404,
            headers={"Cache-Control": "no-store"},
        )
    previous = payload["previous_chapter"]
    next_chapter = payload["next_chapter"]
    book = payload["book"]
    response = {
        "book": {
            "id": book.id,
            "title": book.display_name,
        },
        "chapter": {
            "id": chapter.id,
            "seq_no": chapter.seq_no,
            "title": _chapter_display_name(chapter),
            "word_count": chapter.word_count,
            "content_status": chapter.content_status,
            "paragraphs": payload["paragraphs"],
            "url": str(
                request.url_for(
                    "chapter_reader",
                    book_id=book_id,
                    chapter_id=chapter.id,
                )
            ),
        },
        "previous": _chapter_summary(previous),
        "next": _chapter_summary(next_chapter),
        "catalog_page": payload["catalog_page"],
        "catalog_url": str(
            request.url_for("book_detail", book_id=book_id)
        )
        + f"?chapter_page={payload['catalog_page']}",
        "content_error": payload["content_error"],
    }
    return JSONResponse(
        response,
        headers={
            "Cache-Control": "private, max-age=30",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get(
    "/exclusive-books",
    response_class=HTMLResponse,
    name="exclusive_books",
)
def exclusive_books(
    request: Request,
    page: int = Query(1, ge=1),
    q: str = Query("", max_length=100),
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
):
    settings = request.app.state.settings
    search_query = q.strip()
    pagination = list_books(
        db,
        page=page,
        page_size=settings.novels_page_size,
        access_levels=[2],
        query=search_query,
    )
    return _template_response(
        request,
        "exclusive_books.html",
        {
            "page_title": (
                f"搜索“{search_query}” · 专属小说"
                if search_query
                else "专属小说"
            ),
            "books": pagination.items,
            "pagination": pagination,
            "search_query": search_query,
            "pagination_extra_query": _pagination_extra_query(search_query),
        },
    )


__all__ = ["router", "_register_template_helpers"]

