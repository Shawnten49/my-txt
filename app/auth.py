from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import List, Optional

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Account, AccountRole, AuthSession, Book, utc_now


password_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return password_hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def token_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def seed_admin_account(session: Session) -> None:
    existing = session.scalar(
        select(Account).where(Account.username == "admin")
    )
    if existing is not None:
        return
    now = utc_now()
    session.add(
        Account(
            username="admin",
            display_name="管理员",
            password_hash=hash_password("shawn88"),
            role=AccountRole.ADMIN,
            enabled=True,
            failed_login_count=0,
            locked_until=None,
            last_login_at=None,
            password_changed_at=now,
            created_at=now,
            updated_at=now,
        )
    )
    session.commit()


def create_auth_session(
    session: Session,
    account: Account,
    *,
    duration_seconds: int,
    csrf_token: str,
    user_agent: str = "",
) -> str:
    raw_token = secrets.token_urlsafe(32)
    now = utc_now()
    session.add(
        AuthSession(
            account_id=account.id,
            token_hash=token_hash(raw_token),
            csrf_token_hash=token_hash(csrf_token),
            user_agent=(user_agent or "")[:500] or None,
            ip_hash=None,
            expires_at=now + timedelta(seconds=duration_seconds),
            last_seen_at=now,
            revoked_at=None,
            created_at=now,
            updated_at=now,
        )
    )
    account.last_login_at = now
    account.updated_at = now
    session.commit()
    return raw_token


def load_account_from_cookie(
    session: Session,
    raw_token: Optional[str],
) -> Optional[Account]:
    if not raw_token:
        return None
    auth_session = session.scalar(
        select(AuthSession).where(
            AuthSession.token_hash == token_hash(raw_token),
            AuthSession.revoked_at.is_(None),
            AuthSession.expires_at > utc_now(),
        )
    )
    if auth_session is None:
        return None
    account = session.get(Account, auth_session.account_id)
    if account is None or not account.enabled:
        return None
    session.expunge(account)
    return account


def revoke_current_session(session: Session, raw_token: Optional[str]) -> None:
    if not raw_token:
        return
    auth_session = session.scalar(
        select(AuthSession).where(
            AuthSession.token_hash == token_hash(raw_token),
            AuthSession.revoked_at.is_(None),
        )
    )
    if auth_session is not None:
        auth_session.revoked_at = utc_now()
        auth_session.updated_at = utc_now()
        session.commit()


def revoke_account_sessions(session: Session, account_id: int) -> None:
    now = utc_now()
    for auth_session in session.scalars(
        select(AuthSession).where(
            AuthSession.account_id == account_id,
            AuthSession.revoked_at.is_(None),
        )
    ).all():
        auth_session.revoked_at = now
        auth_session.updated_at = now


def current_account(request: Request) -> Optional[Account]:
    return getattr(request.state, "current_user", None)


def require_user(request: Request) -> Account:
    account = current_account(request)
    if account is None:
        raise HTTPException(status_code=401, detail="请先登录")
    return account


def require_admin(request: Request) -> Account:
    account = require_user(request)
    if account.role != AccountRole.ADMIN:
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return account


def visible_access_levels(account: Optional[Account]) -> List[int]:
    if account is None:
        return [0]
    if account.role == AccountRole.ADMIN:
        return [0, 1, 2]
    return [0, 1]


def can_view_book(book: Book, account: Optional[Account]) -> bool:
    if book.access_level == 0:
        return True
    if book.access_level == 1:
        return account is not None
    if book.access_level == 2:
        return bool(account and account.role == AccountRole.ADMIN)
    return False


def authenticate_account(
    session: Session,
    username: str,
    password: str,
) -> Account:
    normalized_username = username.strip().lower()
    account = session.scalar(
        select(Account).where(Account.username == normalized_username)
    )
    now = utc_now()
    if account is None:
        raise HTTPException(status_code=400, detail="用户名或密码错误")
    if account.locked_until and account.locked_until > now:
        raise HTTPException(
            status_code=429,
            detail="登录失败次数过多，请稍后再试",
        )
    if not account.enabled or not verify_password(
        account.password_hash, password
    ):
        account.failed_login_count += 1
        if account.failed_login_count >= 5:
            account.locked_until = now + timedelta(minutes=15)
            account.failed_login_count = 0
        account.updated_at = now
        session.commit()
        raise HTTPException(status_code=400, detail="用户名或密码错误")
    account.failed_login_count = 0
    account.locked_until = None
    account.updated_at = now
    session.commit()
    return account

