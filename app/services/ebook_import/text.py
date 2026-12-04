from __future__ import annotations

import re
import warnings
from typing import Iterable, List, Optional, Tuple

from bs4 import BeautifulSoup, Comment
from bs4 import XMLParsedAsHTMLWarning

from app.services.ebook_import.types import ParsedChapter


BOOK_HEADER_RE = re.compile(
    r"^\s*(?:(?:书名|小说名|Title)\s*[:：]\s*(?P<named>.+?)"
    r"|《(?P<bracketed>[^》]{1,100})》)\s*$",
    re.IGNORECASE,
)
CHAPTER_RE = re.compile(
    r"^\s*(?:第\s*[\d零〇一二三四五六七八九十百千万两]+\s*[章节回卷]"
    r"|序章|楔子|引子|尾声|终章|番外[\d零一二三四五六七八九十]*"
    r"|Chapter\s+\d+)\b",
    re.IGNORECASE,
)
CHAPTER_NUMBER_RE = re.compile(
    r"第\s*([\d零〇一二三四五六七八九十百千万两]+)\s*[章节回卷]"
)
CHINESE_DIGITS = {
    "零": 0,
    "〇": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}
CHINESE_UNITS = {"十": 10, "百": 100, "千": 1000}


def normalize_text(value: str) -> str:
    normalized = value.replace("\r\n", "\n").replace("\r", "\n")
    normalized = normalized.replace("\u3000", " ")
    normalized = re.sub(r"[ \t]+", " ", normalized)
    normalized = re.sub(r"\n{3,}", "\n\n", normalized)
    return normalized.strip()


def clean_html_to_text(html: str) -> Tuple[str, str]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", XMLParsedAsHTMLWarning)
        soup = BeautifulSoup(html, "lxml")
    for element in soup(
        ["script", "style", "noscript", "nav", "svg", "footer"]
    ):
        element.decompose()
    for comment in soup.find_all(string=lambda value: isinstance(value, Comment)):
        comment.extract()

    heading = ""
    for selector in ("h1", "h2", "h3", "title"):
        node = soup.select_one(selector)
        if node:
            heading = re.sub(r"\s+", " ", node.get_text(" ", strip=True))
            if heading:
                break

    blocks = []
    seen_elements = set()
    for selector in ("h1", "h2", "h3", "p", "blockquote", "li"):
        for element in soup.select(selector):
            if id(element) in seen_elements:
                continue
            seen_elements.add(id(element))
            text = re.sub(r"\s+", " ", element.get_text(" ", strip=True))
            if text:
                blocks.append(text)
    if not blocks:
        fallback = soup.get_text("\n", strip=True)
        blocks = [
            re.sub(r"\s+", " ", line).strip()
            for line in fallback.splitlines()
            if line.strip()
        ]

    while blocks and blocks[0] == heading:
        blocks.pop(0)
    return normalize_text("\n\n".join(blocks)), heading


def parse_chapter_number(title: str) -> Optional[int]:
    match = CHAPTER_NUMBER_RE.search(title)
    if not match:
        return None
    value = match.group(1)
    if value.isdigit():
        return int(value)
    return parse_chinese_number(value)


def parse_chinese_number(value: str) -> int:
    if "万" in value:
        left, right = value.split("万", 1)
        left_number = parse_chinese_number(left) if left else 1
        right_number = parse_chinese_number(right) if right else 0
        return left_number * 10000 + right_number
    total = 0
    current = 0
    for character in value:
        if character in CHINESE_DIGITS:
            current = CHINESE_DIGITS[character]
        elif character in CHINESE_UNITS:
            total += (current or 1) * CHINESE_UNITS[character]
            current = 0
    return total + current


def split_text_into_chapters(
    text: str,
    fallback_prefix: str = "第",
) -> List[ParsedChapter]:
    lines = normalize_text(text).splitlines()
    starts = [
        index for index, line in enumerate(lines) if CHAPTER_RE.match(line)
    ]
    if not starts:
        content = "\n\n".join(
            line.strip() for line in lines if line.strip()
        )
        return (
            [ParsedChapter(1, "正文", content)]
            if content
            else []
        )

    chapters: List[ParsedChapter] = []
    if starts[0] > 0:
        preface = normalize_text("\n".join(lines[: starts[0]]))
        if len(re.sub(r"\s+", "", preface)) >= 80:
            chapters.append(ParsedChapter(1, "前言", preface))

    for offset, start in enumerate(starts):
        end = starts[offset + 1] if offset + 1 < len(starts) else len(lines)
        title = lines[start].strip()
        content = normalize_text("\n".join(lines[start + 1 : end]))
        if not title:
            title = f"{fallback_prefix}{len(chapters) + 1}章"
        chapters.append(
            ParsedChapter(len(chapters) + 1, title, content)
        )
    return chapters


def split_merged_text(
    text: str,
    fallback_title: str,
) -> Tuple[List[Tuple[str, str, float]], List[str]]:
    normalized = normalize_text(text)
    lines = normalized.splitlines()
    headers = []
    for index, line in enumerate(lines):
        match = BOOK_HEADER_RE.match(line)
        if match:
            title = (match.group("named") or match.group("bracketed") or "").strip()
            if title:
                headers.append((index, title))

    warnings: List[str] = []
    if headers:
        sections = []
        for offset, (start, title) in enumerate(headers):
            end = headers[offset + 1][0] if offset + 1 < len(headers) else len(lines)
            section = "\n".join(lines[start + 1 : end])
            sections.append((title, section, 0.95))
        return sections, warnings

    starts = [
        (index, line.strip())
        for index, line in enumerate(lines)
        if CHAPTER_RE.match(line)
    ]
    boundaries = []
    last_number = None
    chapters_since_boundary = 0
    for index, title in starts:
        number = parse_chapter_number(title)
        if (
            number is not None
            and last_number is not None
            and last_number >= 5
            and number <= 2
            and chapters_since_boundary >= 3
        ):
            boundaries.append(index)
            chapters_since_boundary = 0
        chapters_since_boundary += 1
        if number is not None:
            last_number = number

    if not boundaries:
        return [(fallback_title, normalized, 1.0)], warnings

    section_starts = [0] + boundaries
    sections = []
    for offset, start in enumerate(section_starts):
        end = (
            section_starts[offset + 1]
            if offset + 1 < len(section_starts)
            else len(lines)
        )
        section_text = "\n".join(lines[start:end])
        if offset == 0:
            title = fallback_title
        else:
            title = f"{fallback_title} - 第{offset + 1}部"
        sections.append((title, section_text, 0.65))
    warnings.append(
        "检测到章号重新开始，已尝试拆分为多本书，请在确认页核对书名和章节"
    )
    return sections, warnings


def chunked(values: Iterable, size: int):
    batch = []
    for value in values:
        batch.append(value)
        if len(batch) == size:
            yield batch
            batch = []
    if batch:
        yield batch

