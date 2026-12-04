from __future__ import annotations

import re
from typing import Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.auth import hash_password, revoke_account_sessions
from app.models import Account, AccountRole, utc_now
from app.services.pagination import Page


USERNAME_RE = re.compile(r"^[a-z0-9_.-]{3,80}$")


class AccountError(Exception):
    pass


def list_accounts(
    session: Session,
    page: int,
    page_size: int,
    query: str = "",
) -> Page[Account]:
    conditions = []
    query = query.strip()
    if query:
        pattern = f"%{query}%"
        conditions.append(
            or_(
                Account.username.ilike(pattern),
                Account.display_name.ilike(pattern),
            )
        )
    count_statement = select(func.count(Account.id))
    statement = select(Account)
    if conditions:
        count_statement = count_statement.where(*conditions)
        statement = statement.where(*conditions)
    total = session.scalar(count_statement) or 0
    accounts = list(
        session.scalars(
            statement.order_by(Account.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return Page(items=accounts, page=page, page_size=page_size, total=total)


def get_account(session: Session, account_id: int) -> Optional[Account]:
    return session.get(Account, account_id)


def _active_admin_count(session: Session) -> int:
    return (
        session.scalar(
            select(func.count(Account.id)).where(
                Account.role == AccountRole.ADMIN,
                Account.enabled.is_(True),
            )
        )
        or 0
    )


def create_account(
    session: Session,
    username: str,
    display_name: str,
    password: str,
    role: str,
    enabled: bool,
) -> Account:
    normalized_username = username.strip().lower()
    if not USERNAME_RE.fullmatch(normalized_username):
        raise AccountError("用户名只能包含小写字母、数字、点、横线和下划线")
    if role not in {AccountRole.USER, AccountRole.ADMIN}:
        raise AccountError("账号角色不合法")
    if len(password) < 6:
        raise AccountError("密码至少需要 6 个字符")
    if session.scalar(
        select(Account.id).where(Account.username == normalized_username)
    ):
        raise AccountError("用户名已经存在")
    now = utc_now()
    account = Account(
        username=normalized_username,
        display_name=display_name.strip() or normalized_username,
        password_hash=hash_password(password),
        role=role,
        enabled=enabled,
        failed_login_count=0,
        locked_until=None,
        last_login_at=None,
        password_changed_at=now,
        created_at=now,
        updated_at=now,
    )
    session.add(account)
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise
    session.refresh(account)
    return account


def update_account(
    session: Session,
    account_id: int,
    username: str,
    display_name: str,
    password: str,
    role: str,
    enabled: bool,
) -> Account:
    account = session.get(Account, account_id)
    if account is None:
        raise AccountError("账号不存在")
    normalized_username = username.strip().lower()
    if not USERNAME_RE.fullmatch(normalized_username):
        raise AccountError("用户名只能包含小写字母、数字、点、横线和下划线")
    if role not in {AccountRole.USER, AccountRole.ADMIN}:
        raise AccountError("账号角色不合法")
    duplicate = session.scalar(
        select(Account.id).where(
            Account.username == normalized_username,
            Account.id != account_id,
        )
    )
    if duplicate:
        raise AccountError("用户名已经存在")
    if (
        account.role == AccountRole.ADMIN
        and account.enabled
        and (role != AccountRole.ADMIN or not enabled)
        and _active_admin_count(session) <= 1
    ):
        raise AccountError("不能停用或降级最后一个管理员")
    old_role = account.role
    old_enabled = account.enabled
    account.username = normalized_username
    account.display_name = display_name.strip() or normalized_username
    account.role = role
    account.enabled = enabled
    account.updated_at = utc_now()
    if password:
        if len(password) < 6:
            raise AccountError("密码至少需要 6 个字符")
        account.password_hash = hash_password(password)
        account.password_changed_at = utc_now()
        revoke_account_sessions(session, account.id)
    if not enabled or role != old_role or old_enabled != enabled:
        revoke_account_sessions(session, account.id)
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise
    session.refresh(account)
    return account


def delete_account(
    session: Session,
    account_id: int,
    current_account_id: int,
) -> None:
    account = session.get(Account, account_id)
    if account is None:
        raise AccountError("账号不存在")
    if account.id == current_account_id:
        raise AccountError("不能删除当前登录账号")
    if (
        account.role == AccountRole.ADMIN
        and account.enabled
        and _active_admin_count(session) <= 1
    ):
        raise AccountError("不能删除最后一个管理员")
    revoke_account_sessions(session, account.id)
    session.delete(account)
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise

