from __future__ import annotations

import pytest

from app.services.scraper.base import (
    AnalysisResult,
    BookCandidate,
    VerificationRequiredError,
)
from app.services.scraper.strategies.registry import StrategyRegistry
from app.services.scraper.strategies.site_xbookcn import XBookCNBloggerStrategy
from app.services.scraper.site_18mh import Site18MHAdapter


class FakeBodyLocator:
    def inner_text(self, timeout=None):
        del timeout
        return "正在进行安全验证 Cloudflare Ray ID"


class FakePage:
    def __init__(self, url: str, title: str):
        self.url = url
        self._title = title

    def title(self):
        return self._title

    def locator(self, selector):
        assert selector == "body"
        return FakeBodyLocator()


class FakeChapterLinks:
    def __init__(self):
        self.first = self

    def wait_for(self, **_kwargs):
        return None

    def evaluate_all(self, _script):
        return [
            {
                "href": "/novel_chapter/3553/1.html",
                "itemId": "1",
                "itemNo": "第01章",
                "itemName": "第01章",
                "volumeName": "",
                "index": 1,
            },
            {
                "href": "/novel_chapter/3553/2.html",
                "itemId": "2",
                "itemNo": "第02章",
                "itemName": "第02章",
                "volumeName": "",
                "index": 2,
            },
        ]


class FakeHeading:
    def __init__(self, text):
        self.first = self
        self.text = text

    def wait_for(self, **_kwargs):
        return None

    def inner_text(self):
        return self.text


class FakeDetailPage(FakePage):
    def __init__(self):
        super().__init__(
            "https://18mh.net/novel/detail/3553",
            "测试标题",
        )
        self.selectors = []

    def locator(self, selector):
        self.selectors.append(selector)
        if selector == "h1":
            return FakeHeading("测试小说")
        if selector == ".jm-dt-chap a.jm-dt-ch":
            return FakeChapterLinks()
        raise AssertionError(f"unexpected selector: {selector}")


def test_registry_selects_strategy_by_url_and_preferred_name():
    registry = StrategyRegistry()
    assert (
        registry.resolve("https://18mh.net/novel/detail/1").name
        == "18mh"
    )
    assert (
        registry.resolve("https://book.xbookcn.net/search/label/test").name
        == "xbookcn_blogger"
    )
    assert (
        registry.resolve(
            "https://book.xbookcn.net/2026/01/example.html",
            preferred_name="xbookcn_blogger",
        ).name
        == "xbookcn_blogger"
    )


def test_18mh_supports_flat_chapter_grid_without_volume_wrapper():
    strategy = Site18MHAdapter()
    page = FakeDetailPage()
    result = strategy.analyze(page, page.url)
    assert result.adapter == "18mh"
    assert result.parser_version == "3"
    assert len(result.chapters) == 2
    assert ".jm-dt-vol" not in " ".join(page.selectors)


def test_18mh_normalizes_chapter_url_to_detail_url():
    strategy = Site18MHAdapter()
    normalized = strategy.normalize_entry_url(
        "https://18mh.net/novel_chapter/761/7.html"
    )
    assert normalized == "https://18mh.net/novel/detail/761"


def test_18mh_duplicate_item_ids_are_made_unique(monkeypatch):
    strategy = Site18MHAdapter()
    page = FakeDetailPage()

    class DuplicateLinks(FakeChapterLinks):
        def evaluate_all(self, _script):
            return [
                {
                    "href": "/novel_chapter/761/1.html",
                    "itemId": "435",
                    "itemNo": "第1章",
                    "itemName": "开始",
                    "volumeName": "",
                    "index": 1,
                },
                {
                    "href": "/novel_chapter/761/2.html",
                    "itemId": "435",
                    "itemNo": "第2章",
                    "itemName": "继续",
                    "volumeName": "",
                    "index": 2,
                },
            ]

    original_locator = page.locator

    def locator(selector):
        if selector == ".jm-dt-chap a.jm-dt-ch":
            page.selectors.append(selector)
            return DuplicateLinks()
        return original_locator(selector)

    monkeypatch.setattr(page, "locator", locator)
    result = strategy.analyze(page, page.url)
    assert [chapter.item_id for chapter in result.chapters] == ["1", "2"]
    assert result.warnings == []


def test_xbook_detects_cloudflare_verification():
    strategy = XBookCNBloggerStrategy()
    page = FakePage(
        "https://book.xbookcn.net/search/label/test",
        "请稍候…",
    )
    with pytest.raises(VerificationRequiredError):
        strategy._raise_if_verification(page)


def test_xbook_label_chapters_and_sorting(monkeypatch):
    strategy = XBookCNBloggerStrategy()
    posts = [
        {
            "title": "测试 第2章 后来",
            "url": "https://book.xbookcn.net/2026/01/two.html",
            "published_at": "2026-01-02T00:00:00+00:00",
            "description": "",
        },
        {
            "title": "测试 序章 开始",
            "url": "https://book.xbookcn.net/2026/01/one.html",
            "published_at": "2026-01-01T00:00:00+00:00",
            "description": "",
        },
    ]
    monkeypatch.setattr(
        strategy,
        "_collect_label_posts",
        lambda page, url: strategy._sort_posts(posts),
    )
    page = FakePage(
        "https://book.xbookcn.net/search/label/%E6%B5%8B%E8%AF%95",
        "正常页面",
    )
    result = strategy._analyze_label(
        page,
        "https://book.xbookcn.net/search/label/%E6%B5%8B%E8%AF%95",
    )
    assert isinstance(result, AnalysisResult)
    assert result.title == "测试"
    assert result.entry_kind == "label_chapters"
    assert [chapter.item_no for chapter in result.chapters] == ["序章", "第2章"]
    assert result.chapters[0].content_url.endswith("/one.html")
    assert result.chapters[1].sort_order == 2


def test_xbook_chinese_prefixed_chapter_order(monkeypatch):
    strategy = XBookCNBloggerStrategy()
    posts = [
        {"title": "护士淫梦 第八章 后续", "url": "https://book.xbookcn.net/8.html"},
        {"title": "护士淫梦 第二章 发展", "url": "https://book.xbookcn.net/2.html"},
        {"title": "护士淫梦 第一章 开端", "url": "https://book.xbookcn.net/1.html"},
        {"title": "护士淫梦 内容简介", "url": "https://book.xbookcn.net/about.html"},
    ]
    monkeypatch.setattr(
        strategy,
        "_collect_label_posts",
        lambda page, url: strategy._sort_posts(posts),
    )
    page = FakePage(
        "https://book.xbookcn.net/search/label/%E6%B5%8B%E8%AF%95",
        "正常页面",
    )
    result = strategy._analyze_label(
        page,
        "https://book.xbookcn.net/search/label/%E6%B5%8B%E8%AF%95",
    )
    assert [chapter.item_no for chapter in result.chapters] == [
        "第一章",
        "第二章",
        "第八章",
    ]
    assert result.warnings


def test_xbook_shared_label_parts_and_numeric_chapters_form_one_book(
    monkeypatch,
):
    strategy = XBookCNBloggerStrategy()
    posts = [
        {"title": "朱颜血 内容简介", "url": "https://book.xbookcn.net/about.html"},
        {"title": "朱颜血 第二部 夜莲 第二幕", "url": "https://book.xbookcn.net/2_2.html"},
        {"title": "朱颜血 第一部 洁梅", "url": "https://book.xbookcn.net/1.html"},
        {"title": "朱颜血 第二部 夜莲", "url": "https://book.xbookcn.net/2.html"},
        {"title": "朱颜血 第一部 洁梅 第一幕", "url": "https://book.xbookcn.net/1_1.html"},
        {"title": "朱颜血 第一部 洁梅 第二幕", "url": "https://book.xbookcn.net/1_2.html"},
        {"title": "朱颜血 第二部 夜莲 第一幕", "url": "https://book.xbookcn.net/2_1.html"},
        {"title": "朱颜血 第三部 芙蓉 第一章 连心除魔", "url": "https://book.xbookcn.net/3_1.html"},
        {"title": "朱颜血 第三部 芙蓉 第二章 春梦遐思", "url": "https://book.xbookcn.net/3_2.html"},
        {"title": "朱颜血 第三部 芙蓉 终结篇", "url": "https://book.xbookcn.net/3_end.html"},
    ]
    monkeypatch.setattr(
        strategy,
        "_collect_label_posts",
        lambda page, url: posts,
    )
    page = FakePage(
        "https://book.xbookcn.net/search/label/%E6%9C%B1%E9%A2%9C%E8%A1%80",
        "正常页面",
    )

    result = strategy._analyze_label(
        page,
        page.url,
    )

    assert result.title == "朱颜血"
    assert result.entry_kind == "label_chapters"
    assert result.parser_version == "2"
    assert result.book_candidates == []
    assert len(result.chapters) == 9
    assert [chapter.content_url.rsplit("/", 1)[-1] for chapter in result.chapters] == [
        "1.html",
        "1_1.html",
        "1_2.html",
        "2.html",
        "2_1.html",
        "2_2.html",
        "3_1.html",
        "3_2.html",
        "3_end.html",
    ]
    assert result.chapters[0].volume_name == "第一部 洁梅"
    assert result.chapters[1].item_no == "第一部 洁梅 第一幕"
    assert result.chapters[-1].item_no == "第三部 芙蓉 终结篇"
    assert "合并识别为 1 本小说" in " ".join(result.warnings)


def test_xbook_keeps_bare_chapter_number_before_chapter_name():
    strategy = XBookCNBloggerStrategy()

    item_no, item_name = strategy._split_chapter_title(
        "朱颜血 第九部 丹杏 00 楔子",
        1,
        book_title="朱颜血",
    )

    assert item_no == "第九部 丹杏 00"
    assert item_name == "楔子"


def test_xbook_label_returns_book_candidates(monkeypatch):
    strategy = XBookCNBloggerStrategy()
    posts = [
        {
            "title": "小说甲",
            "url": "https://book.xbookcn.net/2026/01/a.html",
            "published_at": "",
            "description": "甲简介",
        },
        {
            "title": "小说乙",
            "url": "https://book.xbookcn.net/2026/01/b.html",
            "published_at": "",
            "description": "乙简介",
        },
    ]
    monkeypatch.setattr(
        strategy,
        "_collect_label_posts",
        lambda page, url: posts,
    )
    page = FakePage(
        "https://book.xbookcn.net/search/label/%E6%B5%8B%E8%AF%95",
        "正常页面",
    )
    result = strategy._analyze_label(
        page,
        "https://book.xbookcn.net/search/label/%E6%B5%8B%E8%AF%95",
    )
    assert result.entry_kind == "book_selection_required"
    assert result.chapters == []
    assert len(result.book_candidates) == 2
    assert isinstance(result.book_candidates[0], BookCandidate)

