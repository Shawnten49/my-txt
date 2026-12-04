"""Concrete source strategies."""

from app.services.scraper.strategies.registry import StrategyRegistry
from app.services.scraper.strategies.site_18mh import Site18MHStrategy
from app.services.scraper.strategies.site_xbookcn import XBookCNBloggerStrategy

__all__ = [
    "StrategyRegistry",
    "Site18MHStrategy",
    "XBookCNBloggerStrategy",
]

