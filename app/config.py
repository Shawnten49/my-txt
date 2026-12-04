from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _path_from_env(name: str, default: Path) -> Path:
    value = os.getenv(name)
    if not value:
        return default
    path = Path(value).expanduser()
    return path if path.is_absolute() else PROJECT_ROOT / path


@dataclass(frozen=True)
class Settings:
    project_root: Path = PROJECT_ROOT
    database_url: str = os.getenv(
        "DATABASE_URL", f"sqlite:///{PROJECT_ROOT / 'data' / 'app.db'}"
    )
    content_root: Path = _path_from_env(
        "CONTENT_ROOT", PROJECT_ROOT / "data" / "content"
    )
    download_drafts_root: Path = _path_from_env(
        "DOWNLOAD_DRAFTS_ROOT", PROJECT_ROOT / "data" / "download_drafts"
    )
    chrome_user_data_dir: Path = _path_from_env(
        "CHROME_USER_DATA_DIR", PROJECT_ROOT / "data" / "chrome-profile"
    )
    ebook_import_root: Path = _path_from_env(
        "EBOOK_IMPORT_ROOT", PROJECT_ROOT / "data" / "ebook_imports"
    )
    novels_page_size: int = int(os.getenv("NOVELS_PAGE_SIZE", "20"))
    chapters_page_size: int = int(os.getenv("CHAPTERS_PAGE_SIZE", "150"))
    downloads_page_size: int = int(os.getenv("DOWNLOADS_PAGE_SIZE", "20"))
    download_items_page_size: int = int(
        os.getenv("DOWNLOAD_ITEMS_PAGE_SIZE", "50")
    )
    analysis_page_size: int = int(os.getenv("ANALYSIS_PAGE_SIZE", "100"))
    management_enabled: bool = os.getenv(
        "MANAGEMENT_ENABLED", "true"
    ).lower() in {"1", "true", "yes", "on"}
    management_books_page_size: int = int(
        os.getenv("MANAGEMENT_BOOKS_PAGE_SIZE", "20")
    )
    management_chapters_page_size: int = int(
        os.getenv("MANAGEMENT_CHAPTERS_PAGE_SIZE", "100")
    )
    standard_books_page_size: int = int(
        os.getenv("STANDARD_BOOKS_PAGE_SIZE", "20")
    )
    author_analysis_worker_enabled: bool = os.getenv(
        "AUTHOR_ANALYSIS_WORKER_ENABLED", "true"
    ).lower() in {"1", "true", "yes", "on"}
    author_analysis_poll_seconds: float = float(
        os.getenv("AUTHOR_ANALYSIS_POLL_SECONDS", "1.5")
    )
    auth_session_cookie: str = os.getenv(
        "AUTH_SESSION_COOKIE", "novel_session"
    )
    auth_session_seconds: int = int(
        os.getenv("AUTH_SESSION_SECONDS", str(7 * 24 * 60 * 60))
    )
    auth_cookie_secure: bool = os.getenv(
        "AUTH_COOKIE_SECURE", "false"
    ).lower() in {"1", "true", "yes", "on"}
    ebook_import_worker_enabled: bool = os.getenv(
        "EBOOK_IMPORT_WORKER_ENABLED", "true"
    ).lower() in {"1", "true", "yes", "on"}
    ebook_import_poll_seconds: float = float(
        os.getenv("EBOOK_IMPORT_POLL_SECONDS", "1.5")
    )
    ebook_import_max_file_size: int = int(
        os.getenv("EBOOK_IMPORT_MAX_FILE_SIZE", str(300 * 1024 * 1024))
    )
    ebook_import_max_chapters: int = int(
        os.getenv("EBOOK_IMPORT_MAX_CHAPTERS", "5000")
    )
    ebook_import_analysis_page_size: int = int(
        os.getenv("EBOOK_IMPORT_ANALYSIS_PAGE_SIZE", "100")
    )
    calibre_executable: str = os.getenv(
        "CALIBRE_EXECUTABLE",
        "/Applications/calibre.app/Contents/MacOS/ebook-convert",
    )
    download_worker_enabled: bool = os.getenv(
        "DOWNLOAD_WORKER_ENABLED", "true"
    ).lower() in {"1", "true", "yes", "on"}
    download_poll_seconds: float = float(
        os.getenv("DOWNLOAD_POLL_SECONDS", "1.5")
    )
    download_max_attempts: int = int(
        os.getenv("DOWNLOAD_MAX_ATTEMPTS", "3")
    )
    download_retry_base_seconds: float = float(
        os.getenv("DOWNLOAD_RETRY_BASE_SECONDS", "1.5")
    )
    download_request_delay_seconds: float = float(
        os.getenv("DOWNLOAD_REQUEST_DELAY_SECONDS", "0.3")
    )
    analysis_ttl_seconds: int = int(
        os.getenv("ANALYSIS_TTL_SECONDS", "7200")
    )
    patchright_cdp_url: str = os.getenv(
        "PATCHRIGHT_CDP_URL", "http://127.0.0.1:9333"
    )
    patchright_timeout_ms: int = int(
        os.getenv("PATCHRIGHT_TIMEOUT_MS", "60000")
    )
    chrome_executable: str = os.getenv(
        "CHROME_EXECUTABLE",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    )

    @property
    def data_root(self) -> Path:
        return self.content_root.parent

    @property
    def templates_root(self) -> Path:
        return self.project_root / "app" / "templates"

    @property
    def static_root(self) -> Path:
        return self.project_root / "app" / "static"

    def ensure_directories(self) -> None:
        self.data_root.mkdir(parents=True, exist_ok=True)
        self.content_root.mkdir(parents=True, exist_ok=True)
        self.download_drafts_root.mkdir(parents=True, exist_ok=True)
        self.chrome_user_data_dir.mkdir(parents=True, exist_ok=True)
        self.ebook_import_root.mkdir(parents=True, exist_ok=True)

