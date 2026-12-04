from __future__ import annotations

import ipaddress
import re
import time
from typing import List
from urllib.parse import urlsplit, urlunsplit

from app.config import Settings
from app.services.scraper.base import (
    AnalysisResult,
    ScrapeError,
    SiteAdapter,
)
from app.services.scraper.browser import PatchrightBrowser
from app.services.scraper.strategies.registry import StrategyRegistry


def canonicalize_url(url: str) -> str:
    raw = (url or "").strip()
    if not raw:
        raise ScrapeError("请输入小说 URL")
    parts = urlsplit(raw)
    if parts.scheme.lower() not in {"http", "https"}:
        raise ScrapeError("只支持 HTTP 或 HTTPS 地址")
    if parts.username or parts.password:
        raise ScrapeError("URL 不能包含用户名或密码")
    hostname = (parts.hostname or "").lower().rstrip(".")
    if not hostname:
        raise ScrapeError("URL 缺少有效域名")
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        address = None
    if address is not None and (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_reserved
    ):
        raise ScrapeError("不允许访问本机或内网地址")
    try:
        port = parts.port
    except ValueError as exc:
        raise ScrapeError("URL 端口不合法") from exc
    netloc = hostname
    if port and not (
        (parts.scheme.lower() == "http" and port == 80)
        or (parts.scheme.lower() == "https" and port == 443)
    ):
        netloc = f"{hostname}:{port}"
    path = parts.path or "/"
    return urlunsplit((parts.scheme.lower(), netloc, path, parts.query, ""))


class NovelScraper:
    def __init__(
        self,
        settings: Settings,
        browser: PatchrightBrowser,
        strategies: List[SiteAdapter] = None,
    ):
        self.settings = settings
        self.browser = browser
        self.registry = StrategyRegistry(strategies)

    def adapter_for(
        self, url: str, preferred_name: str = None
    ) -> SiteAdapter:
        return self.registry.resolve(url, preferred_name=preferred_name)

    def analyze_url(
        self, url: str, preferred_strategy: str = None
    ) -> AnalysisResult:
        canonical_url = canonicalize_url(url)
        strategy = self.adapter_for(canonical_url, preferred_strategy)
        canonical_url = canonicalize_url(
            strategy.normalize_entry_url(canonical_url)
        )
        try:
            with self.browser.page() as page:
                self._goto_with_retry(page, canonical_url)
                if not strategy.supports(page.url):
                    raise ScrapeError("页面跳转到了不受支持的来源站点")
                return strategy.analyze(page, canonical_url)
        except ScrapeError:
            raise
        except Exception as exc:
            raise ScrapeError(f"分析页面失败：{exc}") from exc

    def fetch_chapter_text(
        self, url: str, preferred_strategy: str = None
    ) -> str:
        canonical_url = canonicalize_url(url)
        strategy = self.adapter_for(canonical_url, preferred_strategy)
        try:
            with self.browser.page() as page:
                self._goto_with_retry(page, canonical_url)
                if not strategy.supports(page.url):
                    raise ScrapeError("章节跳转到了不受支持的来源站点")
                return strategy.extract_chapter(page)
        except ScrapeError:
            raise
        except Exception as exc:
            raise ScrapeError(f"抓取章节失败：{exc}") from exc

    def _goto_with_retry(self, page, url: str) -> None:
        last_error = None
        for attempt in range(self.settings.download_max_attempts):
            try:
                page.goto(url, wait_until="domcontentloaded")
                return
            except Exception as exc:
                last_error = exc
                if attempt + 1 < self.settings.download_max_attempts:
                    time.sleep(
                        self.settings.download_retry_base_seconds * (2 ** attempt)
                    )
        error_text = re.sub(r"\s+", " ", str(last_error or ""))[:300]
        raise ScrapeError(f"页面加载失败：{error_text}")

