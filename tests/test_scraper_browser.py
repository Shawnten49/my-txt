from __future__ import annotations

from app.config import Settings
from app.services.scraper.browser import PatchrightBrowser


class FakePage:
    def __init__(self):
        self.closed = False
        self.timeout = None

    def set_default_navigation_timeout(self, timeout):
        self.timeout = timeout

    def close(self):
        self.closed = True


class FakeContext:
    def __init__(self):
        self.page = FakePage()
        self.closed = False
        self.new_page_count = 0

    def new_page(self):
        self.new_page_count += 1
        return self.page

    def close(self):
        self.closed = True


class FakeBrowser:
    def __init__(self, context):
        self.contexts = [context]
        self.connection_options = None

    def new_context(self, **_kwargs):
        raise AssertionError("connect_over_cdp should reuse the existing context")


class FakeChromium:
    def __init__(self, browser):
        self.browser = browser

    def connect_over_cdp(self, _url, **kwargs):
        self.browser.connection_options = kwargs
        return self.browser


class FakePlaywright:
    def __init__(self, browser):
        self.chromium = FakeChromium(browser)
        self.stopped = False

    def stop(self):
        self.stopped = True


class FakeStarter:
    def __init__(self, playwright):
        self.playwright = playwright

    def start(self):
        return self.playwright


def test_cdp_connection_uses_no_defaults_and_reuses_context(monkeypatch):
    context = FakeContext()
    browser = FakeBrowser(context)
    playwright = FakePlaywright(browser)
    manager = PatchrightBrowser(
        Settings(download_worker_enabled=False)
    )
    monkeypatch.setattr(manager, "_cdp_is_ready", lambda: True)
    monkeypatch.setattr(
        "patchright.sync_api.sync_playwright",
        lambda: FakeStarter(playwright),
    )

    with manager.page() as page:
        assert page is context.page

    assert browser.connection_options["no_defaults"] is True
    assert context.new_page_count == 1
    assert context.page.closed is True
    assert context.closed is False
    assert playwright.stopped is True

