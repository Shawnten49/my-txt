from __future__ import annotations

import dataclasses
from typing import Any, Dict, Optional
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.security import get_csrf_token, set_csrf_cookie, verify_csrf
from app.services.download_drafts import DraftError
from app.services.downloads import (
    DownloadControlError,
    DuplicateDownloadError,
    create_download_task,
    get_download_task,
    list_download_items,
    list_download_tasks,
    pause_download_task,
    resume_download_task,
    retry_download_task,
)
from app.services.pagination import Page
from app.services.scraper import ScrapeError
from app.services.scraper.base import VerificationRequiredError


router = APIRouter(prefix="/downloads")


def _templates(request: Request):
    return request.app.state.templates


def _response(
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


@router.get("", response_class=HTMLResponse, name="download_list")
def download_list(
    request: Request,
    page: int = Query(1, ge=1),
    q: str = Query("", max_length=200),
    action: str = Query("", max_length=30),
    action_error: str = Query("", max_length=30),
    affected_chapters: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    settings = request.app.state.settings
    pagination = list_download_tasks(
        db,
        page=page,
        page_size=settings.downloads_page_size,
        query=q,
    )
    token = get_csrf_token(request)
    response = _response(
        request,
        "downloads/list.html",
        {
            "page_title": "下载任务",
            "pagination": pagination,
            "tasks": pagination.items,
            "search_query": q,
            "csrf_token": token,
            "action": action,
            "action_error": action_error,
            "affected_chapters": affected_chapters,
        },
    )
    set_csrf_cookie(response, token)
    return response


@router.get("/new", response_class=HTMLResponse, name="download_new")
def download_new(request: Request):
    return _response(
        request,
        "downloads/new.html",
        {
            "page_title": "新建下载任务",
            "url_value": "",
            "access_level": 0,
            "error": None,
        },
    )


@router.post("/analyze", response_class=HTMLResponse, name="download_analyze")
def download_analyze(
    request: Request,
    url: str = Form(...),
    access_level: int = Form(0),
):
    scraper = request.app.state.scraper
    draft_store = request.app.state.draft_store
    url_value = url.strip()
    if access_level not in {0, 1, 2}:
        return _response(
            request,
            "downloads/new.html",
            {
                "page_title": "新建下载任务",
                "url_value": url_value,
                "access_level": 0,
                "error": "访问权限必须是 0、1 或 2",
            },
            status_code=400,
        )
    try:
        result = scraper.analyze_url(url_value)
        draft = draft_store.save(result, access_level=access_level)
    except VerificationRequiredError as exc:
        return _response(
            request,
            "downloads/new.html",
            {
                "page_title": "新建下载任务",
                "url_value": url_value,
                "access_level": access_level,
                "error": str(exc),
            },
            status_code=423,
        )
    except (ScrapeError, OSError) as exc:
        return _response(
            request,
            "downloads/new.html",
            {
                "page_title": "新建下载任务",
                "url_value": url_value,
                "access_level": access_level,
                "error": str(exc),
            },
            status_code=400,
        )
    return RedirectResponse(
        request.url_for("download_analysis", analysis_id=draft.analysis_id),
        status_code=303,
    )


@router.get(
    "/analyze/{analysis_id}",
    response_class=HTMLResponse,
    name="download_analysis",
)
def download_analysis(
    request: Request,
    analysis_id: str,
    page: int = Query(1, ge=1),
):
    settings = request.app.state.settings
    draft_store = request.app.state.draft_store
    try:
        draft = draft_store.load(analysis_id)
    except DraftError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    start = (page - 1) * settings.analysis_page_size
    end = start + settings.analysis_page_size
    pagination = Page(
        items=draft.chapters[start:end],
        page=page,
        page_size=settings.analysis_page_size,
        total=len(draft.chapters),
    )
    return _response(
        request,
        "downloads/analyze.html",
        {
            "page_title": f"分析结果 · {draft.title}",
            "draft": draft,
            "pagination": pagination,
            "error": None,
        },
    )


@router.post(
    "/analyze/{analysis_id}/select",
    response_class=HTMLResponse,
    name="download_analysis_select",
)
def download_analysis_select(
    request: Request,
    analysis_id: str,
    book_url: str = Form(...),
):
    settings = request.app.state.settings
    draft_store = request.app.state.draft_store
    scraper = request.app.state.scraper
    try:
        draft = draft_store.load(analysis_id)
    except DraftError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    candidate_urls = {candidate.url for candidate in draft.book_candidates}
    if book_url not in candidate_urls:
        raise HTTPException(status_code=400, detail="所选小说不在分析结果中")

    try:
        result = scraper.analyze_url(
            book_url,
            preferred_strategy=draft.adapter,
        )
        selected_draft = draft_store.save(
            result,
            access_level=draft.access_level,
        )
    except VerificationRequiredError as exc:
        pagination = Page(
            items=draft.chapters[: settings.analysis_page_size],
            page=1,
            page_size=settings.analysis_page_size,
            total=len(draft.chapters),
        )
        return _response(
            request,
            "downloads/analyze.html",
            {
                "page_title": f"分析结果 · {draft.title}",
                "draft": draft,
                "pagination": pagination,
                "error": str(exc),
            },
            status_code=423,
        )
    except (ScrapeError, OSError) as exc:
        pagination = Page(
            items=draft.chapters[: settings.analysis_page_size],
            page=1,
            page_size=settings.analysis_page_size,
            total=len(draft.chapters),
        )
        return _response(
            request,
            "downloads/analyze.html",
            {
                "page_title": f"分析结果 · {draft.title}",
                "draft": draft,
                "pagination": pagination,
                "error": str(exc),
            },
            status_code=400,
        )

    draft_store.delete(analysis_id)
    return RedirectResponse(
        request.url_for(
            "download_analysis",
            analysis_id=selected_draft.analysis_id,
        ),
        status_code=303,
    )


@router.post(
    "/analyze/{analysis_id}/start",
    response_class=HTMLResponse,
    name="download_start",
)
def download_start(
    request: Request,
    analysis_id: str,
    access_level: Optional[int] = Form(None),
    db: Session = Depends(get_db),
):
    draft_store = request.app.state.draft_store
    try:
        claimed = draft_store.claim(analysis_id)
    except DraftError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    final_access_level = (
        claimed.draft.access_level if access_level is None else access_level
    )
    if final_access_level not in {0, 1, 2}:
        draft_store.restore(claimed)
        raise HTTPException(status_code=400, detail="访问权限不合法")
    final_draft = dataclasses.replace(
        claimed.draft,
        access_level=final_access_level,
    )
    try:
        main = create_download_task(db, final_draft)
    except DuplicateDownloadError as exc:
        draft_store.discard(claimed)
        return RedirectResponse(
            request.url_for("download_detail", main_id=exc.existing_main_id),
            status_code=303,
        )
    except Exception:
        db.rollback()
        draft_store.restore(claimed)
        raise

    draft_store.discard(claimed)
    return RedirectResponse(
        request.url_for("download_detail", main_id=main.id),
        status_code=303,
    )


@router.post(
    "/{main_id}/pause",
    response_class=HTMLResponse,
    name="download_pause",
)
def download_pause(
    request: Request,
    main_id: int,
    csrf_token: str = Form(...),
    return_page: int = Form(1),
    return_q: str = Form(""),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=403, detail="操作请求校验失败")
    try:
        result = pause_download_task(db, main_id)
    except DownloadControlError as exc:
        return _redirect_to_downloads(
            request, return_page, return_q, action_error=exc.code
        )
    return _redirect_to_downloads(
        request,
        return_page,
        return_q,
        action="paused",
        affected_chapters=result.affected_chapters,
    )


@router.post(
    "/{main_id}/resume",
    response_class=HTMLResponse,
    name="download_resume",
)
def download_resume(
    request: Request,
    main_id: int,
    csrf_token: str = Form(...),
    return_page: int = Form(1),
    return_q: str = Form(""),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=403, detail="操作请求校验失败")
    try:
        result = resume_download_task(db, main_id)
    except DownloadControlError as exc:
        return _redirect_to_downloads(
            request, return_page, return_q, action_error=exc.code
        )
    return _redirect_to_downloads(
        request,
        return_page,
        return_q,
        action="resumed",
        affected_chapters=result.affected_chapters,
    )


@router.post(
    "/{main_id}/retry",
    response_class=HTMLResponse,
    name="download_retry",
)
def download_retry(
    request: Request,
    main_id: int,
    csrf_token: str = Form(...),
    return_page: int = Form(1),
    return_q: str = Form(""),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=403, detail="操作请求校验失败")
    try:
        result = retry_download_task(db, main_id)
    except DownloadControlError as exc:
        return _redirect_to_downloads(
            request, return_page, return_q, action_error=exc.code
        )
    return _redirect_to_downloads(
        request,
        return_page,
        return_q,
        action="retried",
        affected_chapters=result.affected_chapters,
    )


@router.get(
    "/{main_id}",
    response_class=HTMLResponse,
    name="download_detail",
)
def download_detail(
    request: Request,
    main_id: int,
    item_page: int = Query(1, ge=1),
    db: Session = Depends(get_db),
):
    settings = request.app.state.settings
    main = get_download_task(db, main_id)
    if main is None:
        raise HTTPException(status_code=404, detail="下载任务不存在")
    pagination = list_download_items(
        db,
        main_id=main_id,
        page=item_page,
        page_size=settings.download_items_page_size,
    )
    return _response(
        request,
        "downloads/detail.html",
        {
            "page_title": f"下载任务 · {main.title}",
            "main": main,
            "pagination": pagination,
            "items": pagination.items,
        },
    )


def _redirect_to_downloads(
    request: Request,
    return_page: int,
    query: str,
    action: str = "",
    action_error: str = "",
    affected_chapters: int = 0,
):
    parameters: Dict[str, Any] = {"page": return_page}
    if query:
        parameters["q"] = query
    if action:
        parameters["action"] = action
    if action_error:
        parameters["action_error"] = action_error
    if affected_chapters:
        parameters["affected_chapters"] = affected_chapters
    url = str(request.url_for("download_list"))
    return RedirectResponse(f"{url}?{urlencode(parameters)}", status_code=303)


__all__ = ["router"]

