from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import BookAuthorAnalysisStatus
from app.security import get_csrf_token, set_csrf_cookie, verify_csrf
from app.services.author_analysis import (
    AuthorAnalysisError,
    create_author_analysis_run,
    get_author_analysis_run,
    list_author_analysis_items,
)
from app.services.standard_books import (
    get_standard_book,
    list_standard_books,
    save_standard_book,
)


router = APIRouter(prefix="/base-data")


def _templates(request: Request):
    return request.app.state.templates


def _render(
    request: Request,
    name: str,
    context: Dict[str, Any],
    status_code: int = 200,
):
    token = get_csrf_token(request)
    response = _templates(request).TemplateResponse(
        request=request,
        name=name,
        context={"request": request, "csrf_token": token, **context},
        status_code=status_code,
    )
    set_csrf_cookie(response, token)
    return response


@router.get("", response_class=HTMLResponse, name="base_data_books")
@router.get("/books", response_class=HTMLResponse, name="base_data_books_list")
def base_data_books(
    request: Request,
    page: int = Query(1, ge=1),
    q: str = Query("", max_length=200),
    saved: int = Query(0, ge=0, le=1),
    db: Session = Depends(get_db),
):
    settings = request.app.state.settings
    pagination = list_standard_books(
        db,
        page=page,
        page_size=settings.standard_books_page_size,
        query=q,
    )
    return _render(
        request,
        "base_data/books.html",
        {
            "page_title": "基础数据管理",
            "pagination": pagination,
            "books": pagination.items,
            "search_query": q,
            "saved": bool(saved),
        },
    )


@router.get(
    "/books/new",
    response_class=HTMLResponse,
    name="base_data_book_new",
)
def base_data_book_new(request: Request):
    return _render(
        request,
        "base_data/book_form.html",
        {
            "page_title": "新增标准书籍",
            "book": None,
            "error": "",
        },
    )


@router.post(
    "/books/new",
    response_class=HTMLResponse,
    name="base_data_book_create",
)
def base_data_book_create(
    request: Request,
    csrf_token: str = Form(...),
    title: str = Form(...),
    original_title: str = Form(""),
    country: str = Form(""),
    author: str = Form(""),
    translator: str = Form(""),
    publish_time: str = Form(""),
    aliases: str = Form(""),
    notes: str = Form(""),
    enabled: str = Form(""),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=403, detail="保存请求校验失败")
    try:
        saved_book = save_standard_book(
            db,
            title=title,
            original_title=original_title,
            country=country,
            author=author,
            translator=translator,
            publish_time=publish_time,
            aliases=aliases,
            notes=notes,
            enabled=enabled == "1",
        )
    except ValueError as exc:
        return _render(
            request,
            "base_data/book_form.html",
            {
                "page_title": "新增标准书籍",
                "book": None,
                "form_data": {
                    "title": title,
                    "original_title": original_title,
                    "country": country,
                    "author": author,
                    "translator": translator,
                    "publish_time": publish_time,
                    "aliases": aliases,
                    "notes": notes,
                    "enabled": enabled == "1",
                },
                "error": str(exc),
            },
            status_code=400,
        )
    return RedirectResponse(
        f"{request.url_for('base_data_books_list')}?saved=1",
        status_code=303,
    )


@router.get(
    "/books/{standard_book_id}/edit",
    response_class=HTMLResponse,
    name="base_data_book_edit",
)
def base_data_book_edit(
    request: Request,
    standard_book_id: int,
    db: Session = Depends(get_db),
):
    book = get_standard_book(db, standard_book_id)
    if book is None:
        raise HTTPException(status_code=404, detail="标准书籍不存在")
    return _render(
        request,
        "base_data/book_form.html",
        {
            "page_title": "修改标准书籍",
            "book": book,
            "error": "",
        },
    )


@router.post(
    "/books/{standard_book_id}/edit",
    response_class=HTMLResponse,
    name="base_data_book_update",
)
def base_data_book_update(
    request: Request,
    standard_book_id: int,
    csrf_token: str = Form(...),
    title: str = Form(...),
    original_title: str = Form(""),
    country: str = Form(""),
    author: str = Form(""),
    translator: str = Form(""),
    publish_time: str = Form(""),
    aliases: str = Form(""),
    notes: str = Form(""),
    enabled: str = Form(""),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=403, detail="保存请求校验失败")
    try:
        saved_book = save_standard_book(
            db,
            standard_book_id=standard_book_id,
            title=title,
            original_title=original_title,
            country=country,
            author=author,
            translator=translator,
            publish_time=publish_time,
            aliases=aliases,
            notes=notes,
            enabled=enabled == "1",
        )
    except ValueError as exc:
        book = get_standard_book(db, standard_book_id)
        return _render(
            request,
            "base_data/book_form.html",
            {
                "page_title": "修改标准书籍",
                "book": book,
                "error": str(exc),
            },
            status_code=400,
        )
    return RedirectResponse(
        f"{request.url_for('base_data_books_list')}?saved=1",
        status_code=303,
    )


@router.post(
    "/author-analysis/start",
    name="author_analysis_start",
)
def author_analysis_start(
    request: Request,
    csrf_token: str = Form(...),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=403, detail="分析请求校验失败")
    run = create_author_analysis_run(db)
    return RedirectResponse(
        request.url_for("author_analysis_result", run_id=run.id),
        status_code=303,
    )


@router.get(
    "/author-analysis/{run_id}",
    response_class=HTMLResponse,
    name="author_analysis_result",
)
def author_analysis_result(
    request: Request,
    run_id: int,
    db: Session = Depends(get_db),
):
    run = get_author_analysis_run(db, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="分析任务不存在")
    items = list_author_analysis_items(db, run.id)
    return _render(
        request,
        "base_data/author_analysis.html",
        {
            "page_title": "分析书籍作者",
            "run": run,
            "items": items,
            "matched_items": [
                item for item in items if item.standard_book_id is not None
            ],
            "unmatched_items": [
                item for item in items if item.standard_book_id is None
            ],
            "statuses": BookAuthorAnalysisStatus,
        },
    )


@router.get(
    "/author-analysis/{run_id}/status",
    name="author_analysis_status",
)
def author_analysis_status(
    run_id: int,
    db: Session = Depends(get_db),
):
    run = get_author_analysis_run(db, run_id)
    if run is None:
        return JSONResponse({"error": "分析任务不存在"}, status_code=404)
    return JSONResponse(
        {
            "status": run.status,
            "progress": run.progress,
            "matched_count": run.matched_count,
            "suggested_count": run.suggested_count,
            "unmatched_count": run.unmatched_count,
            "saved_count": run.saved_count,
            "failed_count": run.failed_count,
            "error": run.error_msg,
        },
        headers={"Cache-Control": "no-store"},
    )


@router.post(
    "/author-analysis/{run_id}/confirm",
    name="author_analysis_confirm",
)
async def author_analysis_confirm(
    request: Request,
    run_id: int,
    db: Session = Depends(get_db),
):
    form = await request.form()
    if not verify_csrf(request, str(form.get("csrf_token", ""))):
        raise HTTPException(status_code=403, detail="确认请求校验失败")
    run = get_author_analysis_run(db, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="分析任务不存在")
    if run.status != BookAuthorAnalysisStatus.AWAITING_REVIEW:
        raise HTTPException(status_code=409, detail="当前分析任务不能确认")
    selected_ids = {
        int(value)
        for value in form.getlist("analysis_item_ids")
        if str(value).isdigit()
    }
    items = list_author_analysis_items(db, run.id)
    selected_count = 0
    for item in items:
        item.selected = item.id in selected_ids
        item.review_status = 0 if item.selected else 3
        if item.selected:
            selected_count += 1
    if selected_count == 0:
        raise HTTPException(status_code=400, detail="至少勾选一条匹配结果")
    run.status = BookAuthorAnalysisStatus.APPLYING
    run.progress = 0
    run.error_msg = ""
    db.commit()
    return RedirectResponse(
        request.url_for("author_analysis_result", run_id=run.id),
        status_code=303,
    )


__all__ = ["router"]
