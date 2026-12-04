from __future__ import annotations

from dataclasses import dataclass, field
from typing import List


class EbookImportError(Exception):
    pass


class EbookFormatError(EbookImportError):
    pass


class EbookDrmError(EbookImportError):
    pass


class EbookConversionError(EbookImportError):
    pass


@dataclass(frozen=True)
class ParsedChapter:
    seq_no: int
    title: str
    text: str
    source_href: str = ""


@dataclass
class ParsedBook:
    title: str
    author_name: str
    description: str
    chapters: List[ParsedChapter]
    source_section: str = ""
    confidence: float = 1.0


@dataclass
class ParsedEbook:
    source_format: str
    books: List[ParsedBook] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    converted_epub_path: str = ""

