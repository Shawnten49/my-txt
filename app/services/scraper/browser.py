from __future__ import annotations

import subprocess
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from typing import Iterator
from urllib.parse import urlsplit

from app.config import Settings
from app.services.scraper.base import ScrapeError


class PatchrightBrowser:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._lock = threading.Lock()
        self._launched_process = None

    def _cdp_is_ready(self) -> bool:
        version_url = self.settings.patchright_cdp_url.rstrip("/") + "/json/version"
        try:
            with urllib.request.urlopen(version_url, timeout=2):
                return True
        except (urllib.error.URLError, TimeoutError, OSError):
            return False

    def _launch_chrome(self) -> None:
        executable = self.settings.chrome_executable
        parsed = urlsplit(self.settings.patchright_cdp_url)
        if parsed.hostname not in {"127.0.0.1", "localhost"}:
            raise ScrapeError("CDP 地址必须位于本机")
        port = parsed.port or 9222
        command = [
            executable,
            f"--remote-debugging-port={port}",
            "--remote-allow-origins=*",
            f"--user-data-dir={self.settings.chrome_user_data_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            "about:blank",
        ]
        try:
            self._launched_process = subprocess.Popen(
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError as exc:
            raise ScrapeError(f"无法启动 Chrome：{exc}") from exc

    def ensure_ready(self) -> None:
        if self._cdp_is_ready():
            return
        self._launch_chrome()
        for _attempt in range(40):
            if self._cdp_is_ready():
                return
            time.sleep(0.25)
        raise ScrapeError("Chrome 已在启动，但 CDP 端口未能就绪")

    @contextmanager
    def page(self) -> Iterator[object]:
        if not self._lock.acquire(timeout=self.settings.patchright_timeout_ms / 1000):
            raise ScrapeError("浏览器正忙，请稍后重试")
        try:
            self.ensure_ready()
            try:
                from patchright.sync_api import sync_playwright
            except ImportError as exc:
                raise ScrapeError("未安装 Patchright") from exc

            playwright = sync_playwright().start()
            browser = None
            context = None
            page = None
            owns_context = False
            try:
                try:
                    browser = playwright.chromium.connect_over_cdp(
                        self.settings.patchright_cdp_url,
                        timeout=self.settings.patchright_timeout_ms,
                        no_defaults=True,
                    )
                except Exception as exc:
                    raise ScrapeError(
                        f"Chrome CDP 连接失败：{exc}"
                    ) from exc

                if browser.contexts:
                    context = browser.contexts[0]
                else:
                    try:
                        context = browser.new_context(
                            locale="zh-CN",
                            viewport={"width": 1365, "height": 900},
                        )
                        owns_context = True
                    except Exception as exc:
                        raise ScrapeError(
                            f"Chrome 无法创建页面上下文：{exc}"
                        ) from exc
                page = context.new_page()
                page.set_default_navigation_timeout(
                    self.settings.patchright_timeout_ms
                )
                yield page
            finally:
                if page is not None:
                    page.close()
                if context is not None and owns_context:
                    context.close()
                playwright.stop()
        finally:
            self._lock.release()

    def shutdown(self) -> None:
        process = self._launched_process
        self._launched_process = None
        if process is not None and process.poll() is None:
            process.terminate()

