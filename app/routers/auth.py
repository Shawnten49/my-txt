from __future__ import annotations

from typing import Any, Dict
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.auth import (
    authenticate_account,
    create_auth_session,
    current_account,
    revoke_current_session,
)
from app.db import get_db
from app.security import get_csrf_token, set_csrf_cookie, verify_csrf


router = APIRouter()


def _safe_next(value: str) -> str:
    if not value:
        return "/"
    parsed = urlsplit(value)
    if parsed.scheme or parsed.netloc or not value.startswith("/") or value.startswith("//"):
        return "/"
    return value


def _render_login(
    request: Request,
    *,
    error: str = "",
    next_url: str = "/",
    status_code: int = 200,
):
    token = get_csrf_token(request)
    response = request.app.state.templates.TemplateResponse(
        request=request,
        name="auth/login.html",
        context={
            "request": request,
            "page_title": "登录",
            "csrf_token": token,
            "error": error,
            "next_url": _safe_next(next_url),
        },
        status_code=status_code,
    )
    set_csrf_cookie(response, token)
    return response


@router.get("/login", response_class=HTMLResponse, name="login")
def login_page(
    request: Request,
    next: str = Query("/"),
):
    if current_account(request) is not None:
        return RedirectResponse(_safe_next(next), status_code=303)
    return _render_login(request, next_url=next)


@router.post("/login", response_class=HTMLResponse, name="login_submit")
def login_submit(
    request: Request,
    csrf_token: str = Form(...),
    username: str = Form(...),
    password: str = Form(...),
    next: str = Form("/"),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        return _render_login(
            request,
            error="登录请求已过期，请重试",
            next_url=next,
            status_code=403,
        )
    try:
        account = authenticate_account(db, username, password)
    except HTTPException as exc:
        return _render_login(
            request,
            error=str(exc.detail),
            next_url=next,
            status_code=exc.status_code,
        )
    raw_token = create_auth_session(
        db,
        account,
        duration_seconds=request.app.state.settings.auth_session_seconds,
        csrf_token=request.state.csrf_token,
        user_agent=request.headers.get("user-agent", ""),
    )
    response = RedirectResponse(_safe_next(next), status_code=303)
    response.set_cookie(
        request.app.state.settings.auth_session_cookie,
        raw_token,
        max_age=request.app.state.settings.auth_session_seconds,
        httponly=True,
        samesite="lax",
        secure=request.app.state.settings.auth_cookie_secure,
        path="/",
    )
    set_csrf_cookie(response, request.state.csrf_token)
    return response


@router.post("/logout", name="logout")
def logout(
    request: Request,
    csrf_token: str = Form(...),
    db: Session = Depends(get_db),
):
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=403, detail="退出请求校验失败")
    raw_token = request.cookies.get(
        request.app.state.settings.auth_session_cookie
    )
    revoke_current_session(db, raw_token)
    response = RedirectResponse(
        request.url_for("home"),
        status_code=303,
    )
    response.delete_cookie(
        request.app.state.settings.auth_session_cookie,
        path="/",
    )
    return response


__all__ = ["router"]

