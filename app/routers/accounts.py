from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.auth import (
    AccountRole,
    current_account,
    require_admin,
)
from app.db import get_db
from app.security import get_csrf_token, set_csrf_cookie, verify_csrf
from app.services.accounts import (
    AccountError,
    create_account,
    delete_account,
    get_account,
    list_accounts,
    update_account,
)


router = APIRouter(
    prefix="/accounts",
    dependencies=[Depends(require_admin)],
)


def _render(
    request: Request,
    name: str,
    context: Dict[str, Any],
    status_code: int = 200,
):
    token = get_csrf_token(request)
    response = request.app.state.templates.TemplateResponse(
        request=request,
        name=name,
        context={"request": request, "csrf_token": token, **context},
        status_code=status_code,
    )
    set_csrf_cookie(response, token)
    return response


@router.get("", response_class=HTMLResponse, name="account_list")
def account_list(
    request: Request,
    page: int = Query(1, ge=1),
    q: str = Query("", max_length=100),
    db: Session = Depends(get_db),
):
    settings = request.app.state.settings
    pagination = list_accounts(
        db,
        page=page,
        page_size=20,
        query=q,
    )
    return _render(
        request,
        "accounts/list.html",
        {
            "page_title": "账号管理",
            "accounts": pagination.items,
            "pagination": pagination,
            "search_query": q,
            "current": current_account(request),
        },
    )


@router.get("/new", response_class=HTMLResponse, name="account_new")
def account_new(request: Request):
    return _render(
        request,
        "accounts/form.html",
        {
            "page_title": "新增账号",
            "account": None,
            "error": "",
            "roles": AccountRole,
        },
    )


@router.post("/new", response_class=HTMLResponse, name="account_create")
def account_create(
    request: Request,
    csrf_token: str = Form(...),
    username: str = Form(...),
    display_name: str = Form(""),
    password: str = Form(...),
    role: str = Form("user"),
    enabled: str = Form(""),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=403, detail="账号请求校验失败")
    try:
        create_account(
            db,
            username=username,
            display_name=display_name,
            password=password,
            role=role,
            enabled=enabled == "1",
        )
    except AccountError as exc:
        return _render(
            request,
            "accounts/form.html",
            {
                "page_title": "新增账号",
                "account": None,
                "form_data": {
                    "username": username,
                    "display_name": display_name,
                    "role": role,
                    "enabled": enabled == "1",
                },
                "error": str(exc),
                "roles": AccountRole,
            },
            status_code=400,
        )
    return RedirectResponse(request.url_for("account_list"), status_code=303)


@router.get("/{account_id}/edit", response_class=HTMLResponse, name="account_edit")
def account_edit(
    request: Request,
    account_id: int,
    db: Session = Depends(get_db),
):
    account = get_account(db, account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="账号不存在")
    return _render(
        request,
        "accounts/form.html",
        {
            "page_title": "修改账号",
            "account": account,
            "error": "",
            "roles": AccountRole,
        },
    )


@router.post("/{account_id}/edit", response_class=HTMLResponse, name="account_update")
def account_update(
    request: Request,
    account_id: int,
    csrf_token: str = Form(...),
    username: str = Form(...),
    display_name: str = Form(""),
    password: str = Form(""),
    role: str = Form("user"),
    enabled: str = Form(""),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=403, detail="账号请求校验失败")
    try:
        update_account(
            db,
            account_id=account_id,
            username=username,
            display_name=display_name,
            password=password,
            role=role,
            enabled=enabled == "1",
        )
    except AccountError as exc:
        return _render(
            request,
            "accounts/form.html",
            {
                "page_title": "修改账号",
                "account": get_account(db, account_id),
                "error": str(exc),
                "roles": AccountRole,
            },
            status_code=400,
        )
    return RedirectResponse(request.url_for("account_list"), status_code=303)


@router.post("/{account_id}/delete", name="account_delete")
def account_delete(
    request: Request,
    account_id: int,
    csrf_token: str = Form(...),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=403, detail="账号请求校验失败")
    current = current_account(request)
    try:
        delete_account(db, account_id, current.id)
    except AccountError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return RedirectResponse(request.url_for("account_list"), status_code=303)


__all__ = ["router"]
