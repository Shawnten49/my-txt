from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.config import PROJECT_ROOT, Settings
from app.auth import create_auth_session
from app.main import create_app
from app.models import Account
from sqlalchemy import select


@pytest.fixture
def app_env(tmp_path: Path):
    settings = Settings(
        project_root=PROJECT_ROOT,
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        content_root=tmp_path / "content",
        novels_page_size=2,
        chapters_page_size=2,
        downloads_page_size=2,
        download_items_page_size=2,
        analysis_page_size=2,
        ebook_import_root=tmp_path / "ebook_imports",
        management_books_page_size=2,
        management_chapters_page_size=2,
        download_worker_enabled=False,
        ebook_import_worker_enabled=False,
        author_analysis_worker_enabled=False,
        standard_books_page_size=2,
        download_retry_base_seconds=0.01,
        download_request_delay_seconds=0,
    )
    application = create_app(settings=settings)
    with TestClient(application) as client:
        with application.state.session_factory() as session:
            admin = session.scalar(
                select(Account).where(Account.username == "admin")
            )
            assert admin is not None
            session_token = create_auth_session(
                session,
                admin,
                duration_seconds=settings.auth_session_seconds,
                csrf_token="test-csrf-token-0123456789abcdef",
            )
        client.cookies.set(
            settings.auth_session_cookie,
            session_token,
        )
        yield SimpleNamespace(
            app=application,
            client=client,
            settings=settings,
            session_factory=application.state.session_factory,
        )


@pytest.fixture
def source_root(tmp_path: Path) -> Path:
    root = tmp_path / "source"
    root.mkdir()
    return root


def write_chapter(book_dir: Path, filename: str, text: str) -> None:
    book_dir.mkdir(parents=True, exist_ok=True)
    (book_dir / filename).write_text(text, encoding="utf-8")

