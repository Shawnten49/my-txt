from __future__ import annotations

from typing import Any, Dict
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.security import (
    get_csrf_token,
    set_csrf_cookie,
    verify_csrf,
)
from app.services.book_management import (
    ActiveDownloadError,
    UnsafeBookResourceError,
    delete_book_with_resources,
    get_management_book,
    list_management_books,
    list_management_chapters,
    update_book_access_level,
)


router = APIRouter(prefix="/manage")


def _ensure_enabled(request: Request) -> None:
    if not request.app.state.settings.management_enabled:
        raise HTTPException(status_code=404, detail="小说管理未启用")


def _templates(request: Request):
    return request.app.state.templates


def _render(
    request: Request,
    name: str,
    context: Dict[str, Any],
    status_code: int = 200,
):
    _ensure_enabled(request)
    token = get_csrf_token(request)
    response = _templates(request).TemplateResponse(
        request=request,
        name=name,
        context={
            "request": request,
            "csrf_token": token,
            **context,
        },
        status_code=status_code,
    )
    set_csrf_cookie(response, token)
    return response


@router.get("/books", response_class=HTMLResponse, name="manage_books")
def manage_books(
    request: Request,
    page: int = Query(1, ge=1),
    q: str = Query("", max_length=200),
    deleted: int = Query(0, ge=0, le=1),
    deleted_chapters: int = Query(0, ge=0),
    deleted_files: int = Query(0, ge=0),
    deleted_downloads: int = Query(0, ge=0),
    error: str = Query("", max_length=50),
    db: Session = Depends(get_db),
):
    settings = request.app.state.settings
    pagination = list_management_books(
        db,
        page=page,
        page_size=settings.management_books_page_size,
        query=q,
    )
    return _render(
        request,
        "manage/books.html",
        {
            "page_title": "小说管理",
            "pagination": pagination,
            "books": pagination.items,
            "search_query": q,
            "deleted": bool(deleted),
            "deleted_chapters": deleted_chapters,
            "deleted_files": deleted_files,
            "deleted_downloads": deleted_downloads,
            "error": error,
        },
    )


@router.get(
    "/books/{book_id}",
    response_class=HTMLResponse,
    name="manage_book_chapters",
)
def manage_book_chapters(
    request: Request,
    book_id: int,
    page: int = Query(1, ge=1),
    q: str = Query("", max_length=200),
    db: Session = Depends(get_db),
):
    settings = request.app.state.settings
    book = get_management_book(db, book_id)
    if book is None:
        raise HTTPException(status_code=404, detail="小说不存在")
    pagination = list_management_chapters(
        db,
        book_id=book_id,
        page=page,
        page_size=settings.management_chapters_page_size,
        query=q,
    )
    return _render(
        request,
        "manage/book_items.html",
        {
            "page_title": f"章节管理 · {book.display_name}",
            "book": book,
            "pagination": pagination,
            "chapters": pagination.items,
            "search_query": q,
        },
    )


@router.post(
    "/books/{book_id}/access",
    response_class=HTMLResponse,
    name="manage_book_access",
)
def manage_book_access(
    request: Request,
    book_id: int,
    csrf_token: str = Form(...),
    access_level: int = Form(...),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=403, detail="权限修改请求校验失败")
    try:
        update_book_access_level(db, book_id, access_level)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return RedirectResponse(request.url_for("manage_books"), status_code=303)


@router.post(
    "/books/{book_id}/delete",
    response_class=HTMLResponse,
    name="manage_book_delete",
)
def manage_book_delete(
    request: Request,
    book_id: int,
    csrf_token: str = Form(...),
    return_page: int = Form(1),
    return_q: str = Form(""),
    db: Session = Depends(get_db),
):
    _ensure_enabled(request)
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=403, detail="删除请求校验失败")

    settings = request.app.state.settings
    try:
        result = delete_book_with_resources(db, settings, book_id)
    except ActiveDownloadError:
        return _redirect_to_books(
            request,
            return_page=return_page,
            query=return_q,
            error="active_download",
        )
    except UnsafeBookResourceError:
        return _redirect_to_books(
            request,
            return_page=return_page,
            query=return_q,
            error="unsafe_resource",
        )

    if result is None:
        raise HTTPException(status_code=404, detail="小说不存在")
    return _redirect_to_books(
        request,
        return_page=return_page,
        query=return_q,
        deleted=1,
        deleted_chapters=result.chapters,
        deleted_files=result.files,
        deleted_downloads=result.download_tasks,
    )


def _redirect_to_books(
    request: Request,
    return_page: int,
    query: str,
    error: str = "",
    deleted: int = 0,
    deleted_chapters: int = 0,
    deleted_files: int = 0,
    deleted_downloads: int = 0,
):
    parameters = {"page": return_page}
    if query:
        parameters["q"] = query
    if error:
        parameters["error"] = error
    if deleted:
        parameters.update(
            {
                "deleted": 1,
                "deleted_chapters": deleted_chapters,
                "deleted_files": deleted_files,
                "deleted_downloads": deleted_downloads,
            }
        )
    url = str(request.url_for("manage_books"))
    return RedirectResponse(f"{url}?{urlencode(parameters)}", status_code=303)


__all__ = ["router"]
