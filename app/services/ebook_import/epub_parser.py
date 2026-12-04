from __future__ import annotations

import re
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from bs4 import BeautifulSoup, Comment, XMLParsedAsHTMLWarning
from ebooklib import ITEM_DOCUMENT, epub

from app.services.ebook_import.text import (
    clean_html_to_text,
    normalize_text,
    parse_chapter_number,
)
from app.services.ebook_import.types import (
    EbookDrmError,
    EbookFormatError,
    ParsedBook,
    ParsedChapter,
    ParsedEbook,
)


def _metadata_value(book, namespace: str, name: str) -> str:
    values = book.get_metadata(namespace, name)
    if not values:
        return ""
    value = values[0][0]
    return normalize_text(str(value or ""))


def _toc_title_map(toc_items: Iterable) -> Dict[str, str]:
    result: Dict[str, str] = {}

    def visit(items):
        for item in items:
            if isinstance(item, tuple):
                section, children = item
                href = getattr(section, "href", "") or ""
                title = normalize_text(
                    getattr(section, "title", "") or ""
                )
                if href and title:
                    result[href.split("#", 1)[0]] = title
                visit(children)
            else:
                href = getattr(item, "href", "") or ""
                title = normalize_text(getattr(item, "title", "") or "")
                if href and title:
                    result[href.split("#", 1)[0]] = title

    visit(toc_items)
    return result


@dataclass
class _TocBookGroup:
    order: int
    title: str
    targets: List["_TocTarget"] = field(default_factory=list)
    is_section: bool = False


@dataclass
class _TocTarget:
    title: str
    href: str
    doc_path: str
    fragment: str
    order: int


def _target_from_item(item, order: int) -> Optional[_TocTarget]:
    href = (getattr(item, "href", "") or "").strip()
    title = normalize_text(getattr(item, "title", "") or "")
    if not href or not title:
        return None
    doc_path, _, fragment = href.partition("#")
    return _TocTarget(
        title=title,
        href=href,
        doc_path=doc_path,
        fragment=fragment,
        order=order,
    )


def _combine_titles(parent: str, child: str) -> str:
    if not parent:
        return child
    if child == parent or child.startswith(parent + "-"):
        return child
    return f"{parent}-{child}"


def _flatten_toc_children(items: Iterable, start_order: int = 0):
    targets: List[_TocTarget] = []
    order = start_order
    for item in items:
        if isinstance(item, tuple):
            section, children = item
            order += 1
            own_target = _target_from_item(section, order)
            child_targets, order = _flatten_toc_children(children, order)
            if own_target and child_targets:
                first = child_targets[0]
                if own_target.doc_path == first.doc_path:
                    merged = _TocTarget(
                        title=_combine_titles(own_target.title, first.title),
                        href=own_target.href,
                        doc_path=own_target.doc_path,
                        fragment=own_target.fragment,
                        order=own_target.order,
                    )
                    targets.append(merged)
                    targets.extend(child_targets[1:])
                    continue
            if own_target:
                targets.append(own_target)
            targets.extend(child_targets)
        else:
            order += 1
            target = _target_from_item(item, order)
            if target:
                targets.append(target)
    return targets, order


def _extract_toc_groups(toc_items: Iterable) -> List[_TocBookGroup]:
    groups: List[_TocBookGroup] = []
    global_order = 0
    for item in toc_items:
        if isinstance(item, tuple):
            section, children = item
            title = normalize_text(getattr(section, "title", "") or "")
            if not title:
                continue
            targets, global_order = _flatten_toc_children(
                children, global_order + 1
            )
            group = _TocBookGroup(
                order=len(groups),
                title=title,
                targets=targets,
                is_section=True,
            )
            groups.append(group)
        else:
            title = normalize_text(getattr(item, "title", "") or "")
            href = getattr(item, "href", "") or ""
            if title and href:
                global_order += 1
                target = _target_from_item(item, global_order)
                group = _TocBookGroup(
                    order=len(groups),
                    title=title,
                    targets=[target] if target else [],
                    is_section=False,
                )
                groups.append(group)
    return groups


BLOCK_TAGS = ("h1", "h2", "h3", "h4", "p", "blockquote", "li")
HEADING_TAGS = {"h1", "h2", "h3", "h4"}
FOOTNOTE_MARK_RE = re.compile(r"\[\s*\d+\s*\]")


def _comparable_title(value: str) -> str:
    value = FOOTNOTE_MARK_RE.sub("", value)
    value = re.sub(r"\s+", "", value)
    return value.strip("：:，,。.")


def _target_block_index(soup, blocks, target: _TocTarget) -> Optional[int]:
    index_by_element = {id(element): index for index, element in enumerate(blocks)}
    anchor = None
    if target.fragment:
        anchor = soup.find(id=target.fragment)
        if anchor is None:
            anchor = soup.find(attrs={"name": target.fragment})
    if anchor is not None:
        if id(anchor) in index_by_element:
            return index_by_element[id(anchor)]
        parent = anchor.find_parent(BLOCK_TAGS)
        if parent is not None and id(parent) in index_by_element:
            return index_by_element[id(parent)]
        following = anchor.find_next(BLOCK_TAGS)
        if following is not None and id(following) in index_by_element:
            return index_by_element[id(following)]

    title_candidates = {
        _comparable_title(target.title),
        _comparable_title(target.title.split("-")[-1]),
    }
    title_candidates.discard("")
    for element in blocks:
        if element.name not in HEADING_TAGS:
            continue
        text = _comparable_title(
            normalize_text(element.get_text(" ", strip=True))
        )
        if text in title_candidates:
            return index_by_element[id(element)]
    if not target.fragment:
        return 0
    return None


def _split_html_by_targets(
    html: str,
    targets: List[_TocTarget],
) -> Tuple[Dict[int, ParsedChapter], List[str]]:
    warnings_out: List[str] = []
    unique_targets = []
    seen_content_keys = set()
    for target in targets:
        key = (target.doc_path, target.fragment)
        if key in seen_content_keys:
            continue
        seen_content_keys.add(key)
        unique_targets.append(target)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", XMLParsedAsHTMLWarning)
        soup = BeautifulSoup(html, "lxml")
    for element in soup(["script", "style", "noscript", "nav", "svg", "footer"]):
        element.decompose()
    for comment in soup.find_all(
        string=lambda value: isinstance(value, Comment)
    ):
        comment.extract()

    blocks = list(soup.find_all(BLOCK_TAGS))
    resolved = []
    for target in unique_targets:
        index = _target_block_index(soup, blocks, target)
        if index is None:
            warnings_out.append(
                f"未能定位目录锚点：{target.title} ({target.href})"
            )
            continue
        resolved.append((target, index))
    if not resolved:
        whole_text = normalize_text(
            "\n\n".join(
                normalize_text(block.get_text(" ", strip=True))
                for block in blocks
                if normalize_text(block.get_text(" ", strip=True))
            )
        )
        result = {}
        for target in unique_targets:
            result[target.order] = ParsedChapter(
                seq_no=0,
                title=target.title,
                text=whole_text,
                source_href=target.href,
            )
        return result, warnings_out

    resolved.sort(key=lambda pair: pair[1])
    by_order: Dict[int, ParsedChapter] = {}
    for position, (target, start) in enumerate(resolved):
        end = (
            resolved[position + 1][1]
            if position + 1 < len(resolved)
            else len(blocks)
        )
        segment = blocks[start:end]
        while segment and segment[0].name in HEADING_TAGS:
            segment = segment[1:]
        text = normalize_text(
            "\n\n".join(
                normalize_text(block.get_text(" ", strip=True))
                for block in segment
                if normalize_text(block.get_text(" ", strip=True))
            )
        )
        by_order[target.order] = ParsedChapter(
            seq_no=0,
            title=target.title,
            text=text,
            source_href=target.href,
        )
    return by_order, warnings_out


def _looks_like_navigation(name: str, text: str) -> bool:
    lowered = name.lower()
    navigation_name = any(
        marker in lowered
        for marker in ("nav.xhtml", "toc.xhtml", "contents.xhtml", "cover.xhtml")
    )
    return navigation_name and len(re.sub(r"\s+", "", text)) < 200


def _partition_into_books(
    chapters: List[ParsedChapter],
    base_title: str,
) -> Tuple[List[ParsedBook], List[str]]:
    if not chapters:
        return [], []

    boundaries = []
    last_number = None
    since_boundary = 0
    for index, chapter in enumerate(chapters):
        number = parse_chapter_number(chapter.title)
        if (
            number is not None
            and last_number is not None
            and last_number >= 5
            and number <= 2
            and since_boundary >= 3
        ):
            boundaries.append(index)
            since_boundary = 0
        since_boundary += 1
        if number is not None:
            last_number = number

    if not boundaries:
        return (
            [
                ParsedBook(
                    title=base_title,
                    author_name="",
                    description="",
                    chapters=chapters,
                )
            ],
            [],
        )

    starts = [0] + boundaries
    books = []
    for offset, start in enumerate(starts):
        end = starts[offset + 1] if offset + 1 < len(starts) else len(chapters)
        title = (
            base_title
            if offset == 0
            else f"{base_title} - 第{offset + 1}部"
        )
        books.append(
            ParsedBook(
                title=title,
                author_name="",
                description="",
                chapters=chapters[start:end],
                source_section=f"spine:{start}-{end - 1}",
                confidence=0.7,
            )
        )
    return books, [
        "EPUB 中检测到章号重新开始，已尝试拆分为多本书，请在确认页核对"
    ]


def parse_epub(path: Path, fallback_title: str = "") -> ParsedEbook:
    try:
        book = epub.read_epub(str(path))
    except Exception as exc:
        message = str(exc)
        if "drm" in message.lower() or "encrypt" in message.lower():
            raise EbookDrmError("该 EPUB 受 DRM 保护或不支持解密") from exc
        raise EbookFormatError(f"无法读取 EPUB：{message[:300]}") from exc

    title = (
        _metadata_value(book, "DC", "title")
        or fallback_title
        or path.stem
    )
    description = _metadata_value(book, "DC", "description")
    toc_titles = _toc_title_map(book.toc)
    toc_groups = _extract_toc_groups(book.toc)

    spine_documents = []
    for item_id, _linear in book.spine:
        item = book.get_item_with_id(item_id)
        if item is None or item.get_type() != ITEM_DOCUMENT:
            continue
        name = item.get_name()
        content_bytes = item.get_content()
        html = content_bytes.decode("utf-8", errors="replace")
        text, heading = clean_html_to_text(html)
        if not text or _looks_like_navigation(name, text):
            continue
        spine_documents.append((name, html, text, heading))

    usable_groups = [
        group
        for group in toc_groups
        if group.targets and group.is_section
    ]
    if len(usable_groups) >= 2:
        document_targets: Dict[str, Tuple[_TocBookGroup, List[_TocTarget]]] = {}
        for group in usable_groups:
            grouped_by_doc: Dict[str, List[_TocTarget]] = {}
            for target in group.targets:
                grouped_by_doc.setdefault(target.doc_path, []).append(target)
            for doc_path, targets in grouped_by_doc.items():
                document_targets[doc_path] = (group, targets)

        grouped_chapters: Dict[int, List[ParsedChapter]] = {
            group.order: [] for group in usable_groups
        }
        parsing_warnings: List[str] = []
        for name, html, _text, heading in spine_documents:
            key = name.split("#", 1)[0]
            target_info = document_targets.get(key)
            if target_info is None:
                continue
            group, targets = target_info
            segments, doc_warnings = _split_html_by_targets(html, targets)
            parsing_warnings.extend(doc_warnings)
            for target in sorted(targets, key=lambda value: value.order):
                chapter = segments.get(target.order)
                if chapter is None:
                    continue
                if not chapter.text and len(targets) > 1:
                    continue
                chapters_for_group = grouped_chapters[group.order]
                chapters_for_group.append(
                    ParsedChapter(
                        seq_no=len(chapters_for_group) + 1,
                        title=chapter.title or target.title or heading,
                        text=chapter.text,
                        source_href=chapter.source_href,
                    )
                )

        grouped_books = [
            ParsedBook(
                title=group.title,
                author_name="",
                description=description,
                chapters=grouped_chapters[group.order],
                source_section=f"toc:{group.order}",
                confidence=0.95,
            )
            for group in usable_groups
            if grouped_chapters[group.order]
        ]
        if len(grouped_books) >= 2:
            return ParsedEbook(
                source_format="epub",
                books=grouped_books,
                warnings=[
                    f"已按 EPUB 顶层目录拆分为 {len(grouped_books)} 本书，"
                    "请在确认页核对书名和章节",
                    *parsing_warnings,
                ],
            )

    chapters: List[ParsedChapter] = []
    for name, _html, text, heading in spine_documents:
        chapter_title = (
            toc_titles.get(name)
            or toc_titles.get(Path(name).name)
            or heading
            or Path(name).stem
        )
        chapters.append(
            ParsedChapter(
                seq_no=len(chapters) + 1,
                title=chapter_title,
                text=text,
                source_href=name,
            )
        )

    if not chapters:
        raise EbookFormatError("EPUB 中没有提取到有效正文章节")
    books, warnings = _partition_into_books(chapters, title)
    for parsed_book in books:
        parsed_book.author_name = ""
        parsed_book.description = description
        if parsed_book is books[0]:
            parsed_book.confidence = 1.0 if len(books) == 1 else 0.8
    return ParsedEbook(
        source_format="epub",
        books=books,
        warnings=warnings,
    )

