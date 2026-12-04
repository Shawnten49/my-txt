from __future__ import annotations

import hmac
import secrets

from fastapi import Request
from starlette.responses import Response


CSRF_COOKIE_NAME = "novel_csrf"


def get_csrf_token(request: Request) -> str:
    state_token = getattr(request.state, "csrf_token", "")
    if len(state_token) >= 32:
        return state_token
    token = request.cookies.get(CSRF_COOKIE_NAME, "")
    if len(token) >= 32:
        return token
    return secrets.token_urlsafe(32)


def set_csrf_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        CSRF_COOKIE_NAME,
        token,
        max_age=8 * 60 * 60,
        httponly=True,
        samesite="lax",
        secure=False,
        path="/",
    )


def verify_csrf(request: Request, submitted_token: str) -> bool:
    cookie_token = request.cookies.get(CSRF_COOKIE_NAME, "")
    return bool(cookie_token and submitted_token) and hmac.compare_digest(
        cookie_token,
        submitted_token,
    )
