from __future__ import annotations

from typing import Iterable, Optional

from app.services.scraper.base import SiteAdapter, UnsupportedSiteError
from app.services.scraper.strategies.site_18mh import Site18MHStrategy
from app.services.scraper.strategies.site_xbookcn import XBookCNBloggerStrategy


class StrategyRegistry:
    def __init__(self, strategies: Optional[Iterable[SiteAdapter]] = None):
        self.strategies = list(
            strategies
            or [
                Site18MHStrategy(),
                XBookCNBloggerStrategy(),
            ]
        )

    def resolve(
        self,
        url: str,
        preferred_name: Optional[str] = None,
    ) -> SiteAdapter:
        if preferred_name:
            for strategy in self.strategies:
                if strategy.name == preferred_name:
                    return strategy
        for strategy in self.strategies:
            if strategy.supports(url):
                return strategy
        raise UnsupportedSiteError("当前没有可处理该 URL 的来源策略")

    def get(self, name: str) -> SiteAdapter:
        for strategy in self.strategies:
            if strategy.name == name:
                return strategy
        raise UnsupportedSiteError(f"来源策略不存在：{name}")

