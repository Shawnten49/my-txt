from __future__ import annotations

import hashlib
import json
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import (
    EbookImport,
    EbookImportBook,
    EbookImportItem,
    EbookImportStatus,
    utc_now,
)
from app.security import get_csrf_token, set_csrf_cookie, verify_csrf
from app.services.pagination import Page


router = APIRouter(prefix="/ebooks/import")
ALLOWED_EXTENSIONS = {".txt", ".epub", ".mobi", ".azw3"}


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
        context={
            "request": request,
            "csrf_token": token,
            **context,
        },
        status_code=status_code,
    )
    set_csrf_cookie(response, token)
    return response


@router.get("/new", response_class=HTMLResponse, name="ebook_import_new")
def import_new(request: Request):
    return _render(
        request,
        "ebook_import/new.html",
        {
            "page_title": "导入电子书",
            "error": "",
        },
    )


@router.post("/upload", response_class=HTMLResponse, name="ebook_import_upload")
async def import_upload(
    request: Request,
    csrf_token: str = Form(...),
    ebook_file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=403, detail="上传请求校验失败")

    filename = Path(ebook_file.filename or "").name
    extension = Path(filename).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        return _render(
            request,
            "ebook_import/new.html",
            {
                "page_title": "导入电子书",
                "error": "仅支持 TXT、EPUB、MOBI 和 AZW3 文件",
            },
            status_code=400,
        )

    settings = request.app.state.settings
    batch_id = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S") + "-" + uuid.uuid4().hex[:10]
    workspace = settings.ebook_import_root / batch_id
    workspace.mkdir(parents=True, exist_ok=False)
    source_path = workspace / f"source{extension}"
    digest = hashlib.sha256()
    size = 0
    try:
        with source_path.open("wb") as handle:
            while True:
                chunk = await ebook_file.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > settings.ebook_import_max_file_size:
                    raise ValueError(
                        f"文件超过 {settings.ebook_import_max_file_size // (1024 * 1024)}MB 限制"
                    )
                digest.update(chunk)
                handle.write(chunk)
    except ValueError as exc:
        shutil.rmtree(workspace, ignore_errors=True)
        return _render(
            request,
            "ebook_import/new.html",
            {"page_title": "导入电子书", "error": str(exc)},
            status_code=413,
        )
    finally:
        await ebook_file.close()

    if size == 0:
        shutil.rmtree(workspace, ignore_errors=True)
        return _render(
            request,
            "ebook_import/new.html",
            {"page_title": "导入电子书", "error": "文件为空"},
            status_code=400,
        )

    source_sha256 = digest.hexdigest()
    existing = db.scalar(
        select(EbookImport).where(
            EbookImport.source_sha256 == source_sha256
        )
    )
    if existing is not None:
        shutil.rmtree(workspace, ignore_errors=True)
        return RedirectResponse(
            request.url_for("ebook_import_job", import_id=existing.id),
            status_code=303,
        )

    with source_path.open("rb") as handle:
        magic = handle.read(4)
    if extension == ".epub" and not magic.startswith(b"PK"):
        shutil.rmtree(workspace, ignore_errors=True)
        return _render(
            request,
            "ebook_import/new.html",
            {"page_title": "导入电子书", "error": "文件不是有效的 EPUB 容器"},
            status_code=400,
        )

    now = utc_now()
    job = EbookImport(
        batch_id=batch_id,
        original_filename=filename,
        file_ext=extension,
        source_path=f"{batch_id}/{source_path.name}",
        converted_epub_path=None,
        source_sha256=source_sha256,
        source_size=size,
        status=EbookImportStatus.UPLOADED,
        progress=0,
        status_message="文件已上传，等待预分析",
        detected_book_count=0,
        selected_book_count=0,
        generated_book_count=0,
        warnings_json="[]",
        error_msg="",
        run_token=None,
        analyzed_at=None,
        completed_at=None,
        created_at=now,
        updated_at=now,
    )
    db.add(job)
    db.commit()
    return RedirectResponse(
        request.url_for("ebook_import_job", import_id=job.id),
        status_code=303,
    )


@router.get(
    "/{import_id}",
    response_class=HTMLResponse,
    name="ebook_import_job",
)
def import_job(
    request: Request,
    import_id: int,
    db: Session = Depends(get_db),
):
    job = db.get(EbookImport, import_id)
    if job is None:
        raise HTTPException(status_code=404, detail="导入任务不存在")
    candidates = list(
        db.scalars(
            select(EbookImportBook)
            .where(EbookImportBook.import_id == job.id)
            .order_by(EbookImportBook.candidate_index)
        ).all()
    )
    try:
        warnings = json.loads(job.warnings_json or "[]")
    except (TypeError, ValueError):
        warnings = []
    return _render(
        request,
        "ebook_import/analysis.html",
        {
            "page_title": f"导入电子书 · {job.original_filename}",
            "job": job,
            "candidates": candidates,
            "status_labels": EBOOK_STATUS_LABELS,
            "warnings": warnings,
        },
    )


@router.post("/{import_id}/analyze", name="ebook_import_analyze")
def import_analyze(
    request: Request,
    import_id: int,
    csrf_token: str = Form(...),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=403, detail="预分析请求校验失败")
    job = db.get(EbookImport, import_id)
    if job is None:
        raise HTTPException(status_code=404, detail="导入任务不存在")
    if job.status in {
        EbookImportStatus.UPLOADED,
        EbookImportStatus.FAILED,
        EbookImportStatus.AWAITING_CONFIRMATION,
    }:
        job.status = EbookImportStatus.QUEUED_ANALYSIS
        job.progress = 0
        job.status_message = "已提交预分析"
        job.error_msg = ""
        job.updated_at = utc_now()
        db.commit()
    return RedirectResponse(
        request.url_for("ebook_import_job", import_id=job.id),
        status_code=303,
    )


@router.get(
    "/{import_id}/books/{candidate_id}",
    response_class=HTMLResponse,
    name="ebook_import_candidate",
)
def import_candidate(
    request: Request,
    import_id: int,
    candidate_id: int,
    page: int = Query(1, ge=1),
    db: Session = Depends(get_db),
):
    settings = request.app.state.settings
    job = db.get(EbookImport, import_id)
    candidate = db.scalar(
        select(EbookImportBook).where(
            EbookImportBook.id == candidate_id,
            EbookImportBook.import_id == import_id,
        )
    )
    if job is None or candidate is None:
        raise HTTPException(status_code=404, detail="候选书籍不存在")
    total = (
        db.scalar(
            select(func.count(EbookImportItem.id)).where(
                EbookImportItem.import_book_id == candidate.id
            )
        )
        or 0
    )
    items = list(
        db.scalars(
            select(EbookImportItem)
            .where(EbookImportItem.import_book_id == candidate.id)
            .order_by(EbookImportItem.seq_no)
            .offset((page - 1) * settings.ebook_import_analysis_page_size)
            .limit(settings.ebook_import_analysis_page_size)
        ).all()
    )
    pagination = Page(
        items=items,
        page=page,
        page_size=settings.ebook_import_analysis_page_size,
        total=total,
    )
    return _render(
        request,
        "ebook_import/candidate.html",
        {
            "page_title": f"章节预览 · {candidate.display_title}",
            "job": job,
            "candidate": candidate,
            "pagination": pagination,
            "chapters": items,
        },
    )


@router.post("/{import_id}/generate", name="ebook_import_generate")
async def import_generate(
    request: Request,
    import_id: int,
    db: Session = Depends(get_db),
):
    form = await request.form()
    if not verify_csrf(request, str(form.get("csrf_token", ""))):
        raise HTTPException(status_code=403, detail="生成请求校验失败")
    job = db.get(EbookImport, import_id)
    if job is None:
        raise HTTPException(status_code=404, detail="导入任务不存在")
    if job.status != EbookImportStatus.AWAITING_CONFIRMATION:
        raise HTTPException(status_code=409, detail="当前任务不能生成")

    selected_ids = {
        int(value)
        for value in form.getlist("selected_book_ids")
        if str(value).isdigit()
    }
    candidates = list(
        db.scalars(
            select(EbookImportBook).where(
                EbookImportBook.import_id == job.id
            )
        ).all()
    )
    selected_count = 0
    for candidate in candidates:
        selected = candidate.id in selected_ids
        candidate.selected = selected
        candidate.status = 0 if selected else 4
        title = str(form.get(f"title_{candidate.id}", "")).strip()
        if title:
            candidate.display_title = title[:255]
        candidate.updated_at = utc_now()
        if selected:
            selected_count += 1
    if selected_count == 0:
        raise HTTPException(status_code=400, detail="至少选择一本书")
    job.selected_book_count = selected_count
    job.status = EbookImportStatus.GENERATING
    job.progress = 0
    job.status_message = "等待后台生成"
    job.error_msg = ""
    job.updated_at = utc_now()
    db.commit()
    return RedirectResponse(
        request.url_for("ebook_import_job", import_id=job.id),
        status_code=303,
    )


@router.get("/{import_id}/status", name="ebook_import_status")
def import_status(
    import_id: int,
    db: Session = Depends(get_db),
):
    job = db.get(EbookImport, import_id)
    if job is None:
        return JSONResponse({"error": "导入任务不存在"}, status_code=404)
    return JSONResponse(
        {
            "id": job.id,
            "status": job.status,
            "progress": job.progress,
            "message": job.status_message,
            "detected_book_count": job.detected_book_count,
            "selected_book_count": job.selected_book_count,
            "generated_book_count": job.generated_book_count,
            "error": job.error_msg,
        },
        headers={"Cache-Control": "no-store"},
    )


EBOOK_STATUS_LABELS = {
    EbookImportStatus.UPLOADED: "等待预分析",
    EbookImportStatus.QUEUED_ANALYSIS: "预分析排队中",
    EbookImportStatus.ANALYZING: "正在预分析",
    EbookImportStatus.AWAITING_CONFIRMATION: "等待确认",
    EbookImportStatus.GENERATING: "正在生成",
    EbookImportStatus.COMPLETED: "导入完成",
    EbookImportStatus.FAILED: "导入失败",
    EbookImportStatus.PARTIAL: "部分完成",
    EbookImportStatus.CANCELED: "已取消",
}


__all__ = ["router", "EBOOK_STATUS_LABELS"]
