from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Protocol


class ScrapeError(Exception):
    pass


class VerificationRequiredError(ScrapeError):
    pass


class UnsupportedSiteError(ScrapeError):
    pass


@dataclass(frozen=True)
class AnalyzedChapter:
    item_id: str
    item_no: str
    item_name: str
    volume_name: str
    sort_order: int
    content_url: str
    published_at: str = ""

    @property
    def display_name(self) -> str:
        if not self.item_name or self.item_name == self.item_no:
            return self.item_no
        if self.item_name.startswith(self.item_no):
            return self.item_name
        return f"{self.item_no} {self.item_name}".strip()


@dataclass(frozen=True)
class AnalysisResult:
    title: str
    url: str
    final_url: str
    adapter: str
    chapters: List[AnalyzedChapter] = field(default_factory=list)
    parser_version: str = "1"
    entry_kind: str = "detail"
    book_candidates: List["BookCandidate"] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class BookCandidate:
    title: str
    url: str
    author: str = ""
    description: str = ""
    published_at: str = ""


class SiteAdapter(Protocol):
    name: str
    version: str

    def supports(self, url: str) -> bool:
        ...

    def normalize_entry_url(self, url: str) -> str:
        ...

    def analyze(self, page, url: str) -> AnalysisResult:
        ...

    def extract_chapter(self, page) -> str:
        ...

