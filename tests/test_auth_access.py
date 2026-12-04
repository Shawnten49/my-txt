from __future__ import annotations

import re
from pathlib import Path

from sqlalchemy import select

from app.auth import hash_password, verify_password
from app.models import Account, AccountRole, Book, BookItem


def _csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match is not None
    return match.group(1)


def _create_access_books(app_env):
    books = {}
    with app_env.session_factory() as session:
        for level in (0, 1, 2):
            book = Book(
                name=f"权限书籍{level}",
                display_name=f"权限书籍{level}",
                author_id=0,
                source_key=f"access-book-{level}",
                serial_status="unknown",
                access_level=level,
                chapter_count=1,
                word_count=4,
            )
            session.add(book)
            session.flush()
            relative = Path("books") / str(book.id) / "0001.txt"
            path = app_env.settings.content_root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("权限正文", encoding="utf-8")
            session.add(
                BookItem(
                    book_id=book.id,
                    seq_no=1,
                    chapter_name="第一章",
                    content_path=relative.as_posix(),
                    content_status="active",
                    word_count=4,
                )
            )
            books[level] = book.id
        session.commit()
    return books


def _login_as(app_env, username: str, password: str):
    login_page = app_env.client.get("/login")
    token = _csrf_token(login_page.text)
    return app_env.client.post(
        "/login",
        data={
            "csrf_token": token,
            "username": username,
            "password": password,
            "next": "/",
        },
        follow_redirects=False,
    )


def test_admin_seed_and_login_logout(app_env):
    with app_env.session_factory() as session:
        admin = session.scalar(
            select(Account).where(Account.username == "admin")
        )
        assert admin is not None
        assert admin.role == AccountRole.ADMIN
        assert admin.password_hash != "shawn88"
        assert verify_password(admin.password_hash, "shawn88")

    app_env.client.cookies.clear()
    invalid = _login_as(app_env, "admin", "wrong-password")
    assert invalid.status_code == 400
    assert "用户名或密码错误" in invalid.text

    valid = _login_as(app_env, "admin", "shawn88")
    assert valid.status_code == 303
    assert app_env.settings.auth_session_cookie in app_env.client.cookies
    home = app_env.client.get("/")
    assert "账号管理" in home.text
    token = _csrf_token(home.text)
    logout = app_env.client.post(
        "/logout",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    assert logout.status_code == 303
    assert app_env.settings.auth_session_cookie not in app_env.client.cookies


def test_access_levels_for_guest_user_and_admin(app_env):
    books = _create_access_books(app_env)

    app_env.client.cookies.clear()
    guest_home = app_env.client.get("/")
    assert "权限书籍0" in guest_home.text
    assert "权限书籍1" not in guest_home.text
    assert "权限书籍2" not in guest_home.text
    guest_search = app_env.client.get("/?q=权限书籍1")
    assert f"/books/{books[1]}" not in guest_search.text
    assert "没有找到符合条件的书籍" in guest_search.text
    assert "账号管理" not in guest_home.text
    assert app_env.client.get(f"/books/{books[1]}").status_code == 404
    assert app_env.client.get(f"/books/{books[2]}").status_code == 404
    guest_downloads = app_env.client.get("/downloads", follow_redirects=False)
    assert guest_downloads.status_code == 303
    assert "/login" in guest_downloads.headers["location"]

    with app_env.session_factory() as session:
        session.add(
            Account(
                username="reader",
                display_name="普通读者",
                password_hash=hash_password("reader88"),
                role=AccountRole.USER,
                enabled=True,
                failed_login_count=0,
            )
        )
        session.commit()
    user_login = _login_as(app_env, "reader", "reader88")
    assert user_login.status_code == 303
    user_home = app_env.client.get("/")
    assert "权限书籍0" in user_home.text
    assert "权限书籍1" in user_home.text
    assert "权限书籍2" not in user_home.text
    assert "专属小说" not in user_home.text
    user_search = app_env.client.get("/?q=权限书籍2")
    assert f"/books/{books[2]}" not in user_search.text
    assert "没有找到符合条件的书籍" in user_search.text
    assert app_env.client.get(f"/books/{books[1]}").status_code == 200
    assert app_env.client.get(f"/books/{books[2]}").status_code == 404
    assert app_env.client.get("/downloads").status_code == 403

    with app_env.session_factory() as session:
        admin = session.scalar(
            select(Account).where(Account.username == "admin")
        )
    assert admin is not None
    app_env.client.cookies.clear()
    assert _login_as(app_env, "admin", "shawn88").status_code == 303
    admin_home = app_env.client.get("/")
    assert "权限书籍0" in admin_home.text
    assert "权限书籍1" in admin_home.text
    assert "权限书籍2" not in admin_home.text
    assert "专属小说" in admin_home.text
    admin_search_exclusive = app_env.client.get("/?q=权限书籍2")
    assert f"/books/{books[2]}" not in admin_search_exclusive.text
    assert "没有找到符合条件的书籍" in admin_search_exclusive.text
    assert "打开专属小说" not in admin_search_exclusive.text
    admin_search_visible = app_env.client.get("/?q=权限书籍1")
    assert f"/books/{books[1]}" in admin_search_visible.text
    assert f"/books/{books[0]}" not in admin_search_visible.text
    assert "打开专属小说" not in admin_search_visible.text
    assert app_env.client.get(f"/books/{books[2]}").status_code == 200
    exclusive = app_env.client.get("/exclusive-books")
    assert exclusive.status_code == 200
    assert "权限书籍2" in exclusive.text
    assert "权限书籍1" not in exclusive.text
    exclusive_search = app_env.client.get("/exclusive-books?q=权限书籍2")
    assert f"/books/{books[2]}" in exclusive_search.text
    exclusive_search_visible = app_env.client.get(
        "/exclusive-books?q=权限书籍1"
    )
    assert f"/books/{books[1]}" not in exclusive_search_visible.text
    assert "没有找到符合条件的专属小说" in exclusive_search_visible.text


def test_account_management_crud(app_env):
    accounts_page = app_env.client.get("/accounts")
    assert accounts_page.status_code == 200
    token = _csrf_token(accounts_page.text)
    create = app_env.client.post(
        "/accounts/new",
        data={
            "csrf_token": token,
            "username": "editor",
            "display_name": "编辑用户",
            "password": "editor88",
            "role": "user",
            "enabled": "1",
        },
        follow_redirects=False,
    )
    assert create.status_code == 303
    with app_env.session_factory() as session:
        account = session.scalar(
            select(Account).where(Account.username == "editor")
        )
        assert account is not None
        assert verify_password(account.password_hash, "editor88")
        account_id = account.id

    edit_page = app_env.client.get(f"/accounts/{account_id}/edit")
    token = _csrf_token(edit_page.text)
    update = app_env.client.post(
        f"/accounts/{account_id}/edit",
        data={
            "csrf_token": token,
            "username": "editor",
            "display_name": "高级编辑",
            "password": "",
            "role": "user",
            "enabled": "1",
        },
        follow_redirects=False,
    )
    assert update.status_code == 303
    with app_env.session_factory() as session:
        account = session.get(Account, account_id)
        assert account is not None
        assert account.display_name == "高级编辑"

    token = _csrf_token(app_env.client.get("/accounts").text)
    deletion = app_env.client.post(
        f"/accounts/{account_id}/delete",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    assert deletion.status_code == 303
    with app_env.session_factory() as session:
        assert session.get(Account, account_id) is None

