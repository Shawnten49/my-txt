from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Optional
from urllib.parse import quote

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from jinja2 import Environment, FileSystemLoader, select_autoescape
from starlette.templating import Jinja2Templates

from app.config import Settings
from app.auth import load_account_from_cookie, require_admin
from app.db import create_database_engine, create_session_factory, init_database
from app.routers.accounts import router as accounts_router
from app.routers.auth import router as auth_router
from app.routers.downloads import router as downloads_router
from app.routers.base_data import router as base_data_router
from app.routers.ebook_import import router as ebook_import_router
from app.routers.manage import router as manage_router
from app.routers.pages import _register_template_helpers, router
from app.services.download_drafts import DraftStore
from app.services.download_worker import DownloadWorker
from app.services.author_analysis import AuthorAnalysisWorker
from app.services.ebook_import.worker import EbookImportWorker
from app.services.scraper.browser import PatchrightBrowser
from app.services.scraper.service import NovelScraper
from app.security import CSRF_COOKIE_NAME, get_csrf_token, set_csrf_cookie


def create_app(
    settings: Optional[Settings] = None,
    database_url_override: Optional[str] = None,
) -> FastAPI:
    settings = settings or Settings()
    engine = create_database_engine(database_url_override or settings.database_url)
    session_factory = create_session_factory(engine)
    settings.ensure_directories()
    browser_manager = PatchrightBrowser(settings)
    scraper = NovelScraper(settings, browser_manager)
    draft_store = DraftStore(
        root=settings.download_drafts_root,
        ttl_seconds=settings.analysis_ttl_seconds,
    )
    download_worker = DownloadWorker(
        session_factory=session_factory,
        settings=settings,
        scraper=scraper,
    )
    ebook_import_worker = EbookImportWorker(
        session_factory=session_factory,
        settings=settings,
    )
    author_analysis_worker = AuthorAnalysisWorker(
        session_factory=session_factory,
        settings=settings,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        init_database(engine)
        if settings.download_worker_enabled:
            download_worker.start()
        if settings.ebook_import_worker_enabled:
            ebook_import_worker.start()
        if settings.author_analysis_worker_enabled:
            author_analysis_worker.start()
        try:
            yield
        finally:
            author_analysis_worker.stop()
            ebook_import_worker.stop()
            download_worker.stop()
            browser_manager.shutdown()
            engine.dispose()

    app = FastAPI(
        title="个人小说网站",
        description="基于本地 TXT 文件的个人小说阅读站",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.browser_manager = browser_manager
    app.state.scraper = scraper
    app.state.draft_store = draft_store
    app.state.download_worker = download_worker
    app.state.ebook_import_worker = ebook_import_worker
    app.state.author_analysis_worker = author_analysis_worker

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        if request.url.path.startswith("/static/"):
            return await call_next(request)
        token = get_csrf_token(request)
        request.state.csrf_token = token
        raw_session = request.cookies.get(settings.auth_session_cookie)
        account = None
        with session_factory() as session:
            account = load_account_from_cookie(session, raw_session)
        request.state.current_user = account
        response = await call_next(request)
        set_csrf_cookie(response, token)
        if raw_session and account is None:
            response.delete_cookie(settings.auth_session_cookie, path="/")
        return response

    templates = Jinja2Templates(
        env=Environment(
            loader=FileSystemLoader(str(settings.templates_root)),
            autoescape=select_autoescape(("html", "xml")),
        )
    )
    _register_template_helpers(templates)
    app.state.templates = templates

    app.mount("/static", StaticFiles(directory=str(settings.static_root)), name="static")
    app.include_router(router)
    app.include_router(auth_router)
    app.include_router(accounts_router)
    app.include_router(
        downloads_router,
        dependencies=[Depends(require_admin)],
    )
    app.include_router(
        ebook_import_router,
        dependencies=[Depends(require_admin)],
    )
    app.include_router(
        base_data_router,
        dependencies=[Depends(require_admin)],
    )
    app.include_router(
        manage_router,
        dependencies=[Depends(require_admin)],
    )

    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException):
        if exc.status_code == 401:
            next_path = request.url.path
            if request.url.query:
                next_path += "?" + request.url.query
            return RedirectResponse(
                f"/login?next={quote(next_path, safe='')}",
                status_code=303,
            )
        template_name = "404.html" if exc.status_code == 404 else "error.html"
        return templates.TemplateResponse(
            request=request,
            name=template_name,
            context={
                "request": request,
                "page_title": f"{exc.status_code} · 页面错误",
                "status_code": exc.status_code,
                "detail": exc.detail,
            },
            status_code=exc.status_code,
        )

    return app


app = create_app()

