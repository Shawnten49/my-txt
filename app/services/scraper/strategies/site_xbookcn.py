from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Dict, List, Optional
from urllib.parse import unquote, urljoin, urlsplit

from app.services.scraper.base import (
    AnalysisResult,
    AnalyzedChapter,
    BookCandidate,
    ScrapeError,
    VerificationRequiredError,
)


NUMBER_PATTERN = r"[\d一二三四五六七八九十百千万零〇两]+"
CHAPTER_MARKER_RE = re.compile(
    rf"(序章|楔子|引子|尾声|终章|最终回|终结篇|大结局|另一种结局|"
    rf"番外[一二三四五六七八九十\d]*|"
    rf"第{NUMBER_PATTERN}[章节回幕])"
    rf"[\s:：、·._-]*(.*)$"
)
CHAPTER_NUMBER_RE = re.compile(
    rf"第({NUMBER_PATTERN})[章节回幕]"
)
BARE_CHAPTER_RE = re.compile(
    r"^(?P<number>\d{1,4})(?:\s+|$)(?P<name>.*)$"
)
BARE_CHAPTER_IN_TEXT_RE = re.compile(
    r"(?:^|\s)(?P<number>\d{1,4})(?=\s|$)"
)
VOLUME_RE = re.compile(
    rf"^第(?P<number>{NUMBER_PATTERN})"
    r"(?P<unit>部|卷|篇)\s*(?P<tail>.*)$"
)
NON_CHAPTER_TITLE_RE = re.compile(
    r"(?:^|\s)(?:内容简介|作品简介|书籍简介|本书简介|作者简介|版权声明|公告)\s*$"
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


class XBookCNBloggerStrategy:
    name = "xbookcn_blogger"
    version = "2"
    supported_hosts = {"book.xbookcn.net"}
    max_label_pages = 50
    max_posts = 5000

    def supports(self, url: str) -> bool:
        return (urlsplit(url).hostname or "").lower() in self.supported_hosts

    def normalize_entry_url(self, url: str) -> str:
        return url

    def analyze(
        self,
        page,
        entry_url: str,
        preferred_title: Optional[str] = None,
    ) -> AnalysisResult:
        self._raise_if_verification(page)
        kind = self.entry_kind(page.url)
        if kind in {"label_index", "search_index"}:
            return self._analyze_label(page, entry_url)
        if kind == "post":
            return self._analyze_post(page, entry_url)
        raise ScrapeError("无法识别该 Blogger 页面类型")

    def entry_kind(self, url: str) -> str:
        path = urlsplit(url).path
        if path.startswith("/search/label/"):
            return "label_index"
        if path.startswith("/search"):
            return "search_index"
        if re.search(r"/\d{4}/\d{2}/[^/]+\.html$", path):
            return "post"
        return "unknown"

    def _raise_if_verification(self, page) -> None:
        title = (page.title() or "").strip()
        if title in {"请稍候…", "请稍候...", "Just a moment..."}:
            raise VerificationRequiredError(
                "目标站点要求 Cloudflare 安全验证，请在专用 Chrome 中完成验证后重试"
            )
        try:
            body_text = page.locator("body").inner_text(timeout=2000)
        except Exception:
            body_text = ""
        if "正在进行安全验证" in body_text and "Cloudflare" in body_text:
            raise VerificationRequiredError(
                "目标站点要求 Cloudflare 安全验证，请在专用 Chrome 中完成验证后重试"
            )

    def _analyze_label(self, page, entry_url: str) -> AnalysisResult:
        posts = self._collect_label_posts(page, entry_url)
        if not posts:
            raise ScrapeError("标签页中没有找到任何 Blogger 文章")

        fallback_title = self._title_from_label(entry_url) or "XBookCN 小说"
        shared_book_title = self._shared_label_book_title(
            posts, fallback_title
        )
        if shared_book_title or self._looks_like_chapters(posts):
            chapter_posts = [
                post
                for post in posts
                if not self._is_non_chapter_post(
                    post["title"], shared_book_title
                )
            ]
            ignored_count = len(posts) - len(chapter_posts)
            warnings = []
            if ignored_count:
                warnings.append(
                    f"已忽略 {ignored_count} 篇非章节文章，例如内容简介"
                )
            if shared_book_title and len(chapter_posts) >= 2:
                warnings.append(
                    f"已将标签页中的共同系列合并识别为 1 本小说《"
                    f"{shared_book_title}》"
                )
            chapters = self._posts_to_chapters(
                self._sort_posts(
                    chapter_posts,
                    book_title=shared_book_title,
                ),
                book_title=shared_book_title,
            )
            return AnalysisResult(
                title=fallback_title,
                url=entry_url,
                final_url=page.url,
                adapter=self.name,
                chapters=chapters,
                parser_version=self.version,
                entry_kind="label_chapters",
                warnings=warnings,
            )

        candidates = [
            BookCandidate(
                title=post["title"],
                url=post["url"],
                description=post.get("description", ""),
                published_at=post.get("published_at", ""),
            )
            for post in self._sort_posts(posts)
        ]
        return AnalysisResult(
            title=fallback_title,
            url=entry_url,
            final_url=page.url,
            adapter=self.name,
            chapters=[],
            parser_version=self.version,
            entry_kind="book_selection_required",
            book_candidates=candidates,
            warnings=["标签页包含多篇文章，请选择要下载的小说入口"],
        )

    def _analyze_post(self, page, entry_url: str) -> AnalysisResult:
        title = self._post_title(page) or self._title_from_post_url(entry_url)
        body = page.locator(".post-body, .entry-content, article").first
        try:
            body.wait_for(state="attached", timeout=15000)
        except Exception as exc:
            raise ScrapeError("未能识别 Blogger 文章正文") from exc

        chapter_links = body.locator("a[href]").evaluate_all(
            """nodes => nodes.map(a => ({
                text: (a.innerText || '').replace(/\\s+/g, ' ').trim(),
                href: a.href
            })).filter(item => item.href.includes('book.xbookcn.net'))
              .filter(item => /(?:序章|楔子|引子|尾声|终章|第[\\d一二三四五六七八九十百千万零〇两]+[章节回卷])/.test(item.text))"""
        )
        if not chapter_links:
            chapter = AnalyzedChapter(
                item_id=self._stable_item_id(entry_url),
                item_no="正文",
                item_name=title,
                volume_name="",
                sort_order=1,
                content_url=entry_url,
            )
            return AnalysisResult(
                title=title,
                url=entry_url,
                final_url=page.url,
                adapter=self.name,
                chapters=[chapter],
                parser_version=self.version,
                entry_kind="single_post_chapter",
            )

        chapters = []
        seen = set()
        for index, raw in enumerate(chapter_links, start=1):
            href = urljoin(page.url, raw["href"])
            if href in seen:
                continue
            seen.add(href)
            item_no, item_name = self._split_chapter_title(raw["text"], index)
            chapters.append(
                AnalyzedChapter(
                    item_id=self._stable_item_id(href),
                    item_no=item_no,
                    item_name=item_name,
                    volume_name="",
                    sort_order=index,
                    content_url=href,
                )
            )
        return AnalysisResult(
            title=title,
            url=entry_url,
            final_url=page.url,
            adapter=self.name,
            chapters=chapters,
            parser_version=self.version,
            entry_kind="post_chapter_index",
        )

    def _collect_label_posts(self, page, first_url: str) -> List[Dict[str, str]]:
        posts: List[Dict[str, str]] = []
        seen_urls = set()
        seen_pages = set()
        current_url = first_url

        for _page_number in range(self.max_label_pages):
            if current_url in seen_pages:
                break
            seen_pages.add(current_url)
            if page.url != current_url:
                page.goto(current_url, wait_until="domcontentloaded")
            self._raise_if_verification(page)
            page.locator(".blog-posts, .post, article").first.wait_for(
                state="attached", timeout=15000
            )

            page_posts = page.locator(
                ".blog-posts .post, .blog-post, article.post"
            ).evaluate_all(
                """nodes => nodes.map(node => {
                    const titleNode = node.querySelector(
                        '.post-title a, .entry-title a, h2 a, h3 a'
                    );
                    const timeNode = node.querySelector('time[datetime]');
                    const bodyNode = node.querySelector('.post-body, .entry-content');
                    const canonical = node.querySelector(
                        '.post-title a, .entry-title a, h2 a, h3 a'
                    );
                    return {
                        title: (titleNode?.innerText || '').replace(/\\s+/g, ' ').trim(),
                        url: titleNode?.href || canonical?.href || '',
                        published_at: timeNode?.getAttribute('datetime') || '',
                        description: (bodyNode?.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 300)
                    };
                }).filter(item => item.title && item.url)"""
            )
            for post in page_posts:
                if post["url"] in seen_urls:
                    continue
                seen_urls.add(post["url"])
                posts.append(post)
                if len(posts) >= self.max_posts:
                    return posts

            next_url = self._next_page_url(page)
            if not next_url or next_url in seen_pages:
                break
            current_url = next_url
        return posts

    def _next_page_url(self, page) -> Optional[str]:
        selectors = [
            "#blog-pager-older-link a",
            ".blog-pager-older-link",
            "a.blog-pager-older-link",
            "link[rel='next']",
        ]
        for selector in selectors:
            locator = page.locator(selector).first
            if locator.count() == 0:
                continue
            href = locator.get_attribute("href")
            if href:
                return urljoin(page.url, href)
        try:
            links = page.locator("a[href]").evaluate_all(
                """nodes => nodes.map(a => ({
                    text: (a.innerText || '').trim(),
                    href: a.href
                })).filter(item => /较旧|上一页|Older|Newer/.test(item.text))"""
            )
            if links:
                return links[0]["href"]
        except Exception:
            pass
        return None

    def _sort_posts(
        self,
        posts: List[Dict[str, str]],
        book_title: str = "",
    ) -> List[Dict[str, str]]:
        def sort_key(post):
            value = post.get("published_at", "")
            if value:
                try:
                    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
                    if parsed.tzinfo is None:
                        parsed = parsed.replace(tzinfo=timezone.utc)
                    return parsed.timestamp()
                except ValueError:
                    pass
            return float("-inf")

        structures = [
            self._parse_title_structure(post.get("title", ""), book_title)
            for post in posts
        ]
        if (
            sum(structure["structured"] for structure in structures) >= 2
        ):
            indexed_posts = list(enumerate(zip(structures, posts)))
            indexed_posts.sort(
                key=lambda item: (
                    item[1][0]["volume_number"]
                    if item[1][0]["volume_number"] is not None
                    else 0,
                    item[1][0]["chapter_number"],
                    item[0],
                )
            )
            return [post for _index, (_structure, post) in indexed_posts]
        if any(post.get("published_at") for post in posts):
            return sorted(posts, key=sort_key)
        return list(reversed(posts))

    def _shared_label_book_title(
        self,
        posts: List[Dict[str, str]],
        label_title: str,
    ) -> str:
        normalized_label = self._normalize_title(label_title)
        if not normalized_label or len(posts) < 2:
            return ""
        matches = sum(
            1
            for post in posts
            if self._strip_book_title(
                self._normalize_title(post.get("title", "")),
                normalized_label,
            )
            is not None
        )
        if matches >= 2 and matches / len(posts) >= 0.6:
            return normalized_label
        return ""

    def _is_non_chapter_post(self, title: str, book_title: str) -> bool:
        relative = self._strip_book_title(
            self._normalize_title(title),
            self._normalize_title(book_title),
        )
        return bool(
            NON_CHAPTER_TITLE_RE.search(
                relative if relative is not None else title
            )
        )

    def _normalize_title(self, title: str) -> str:
        return re.sub(r"\s+", " ", title or "").strip()

    def _strip_book_title(
        self,
        title: str,
        book_title: str,
    ) -> Optional[str]:
        if not book_title:
            return title
        if title == book_title:
            return ""
        if not title.startswith(book_title):
            return None
        remainder = title[len(book_title):]
        if remainder and (
            remainder[0].isspace()
            or remainder[0] in "-_·:：、,，"
        ):
            return remainder.lstrip(" \t-_·:：、,，")
        return None

    def _chapter_fragment_start(self, text: str) -> Optional[int]:
        starts = []
        marker = CHAPTER_MARKER_RE.search(text)
        if marker:
            starts.append(marker.start())
        bare_number = BARE_CHAPTER_IN_TEXT_RE.search(text)
        if bare_number:
            starts.append(bare_number.start("number"))
        return min(starts) if starts else None

    def _parse_title_structure(
        self,
        title: str,
        book_title: str = "",
    ) -> Dict[str, object]:
        normalized = self._normalize_title(title)
        relative = self._strip_book_title(
            normalized,
            self._normalize_title(book_title),
        )
        if relative is None:
            relative = normalized

        volume_name = ""
        volume_number = None
        chapter_text = relative
        volume_match = VOLUME_RE.match(relative)
        if volume_match:
            volume_number = self._parse_number(volume_match.group("number"))
            volume_number_text = volume_match.group("number")
            volume_unit = volume_match.group("unit")
            tail = volume_match.group("tail").strip()
            fragment_start = self._chapter_fragment_start(tail)
            if fragment_start is None:
                part_name = tail
                chapter_text = ""
            else:
                part_name = tail[:fragment_start].strip()
                chapter_text = tail[fragment_start:].strip()
            volume_name = f"第{volume_number_text}{volume_unit}"
            if part_name:
                volume_name = f"{volume_name} {part_name}"

        marker_item_no, item_name = self._split_chapter_fragment(
            chapter_text
        )
        chapter_number = self._chapter_fragment_sort_key(chapter_text)
        if volume_name:
            if marker_item_no:
                item_no = f"{volume_name} {marker_item_no}"
            else:
                item_no = volume_name
            if not chapter_text:
                chapter_number = -1
        else:
            item_no = marker_item_no or relative

        structured = bool(volume_name or marker_item_no)
        if chapter_number is None:
            chapter_number = 999998 if structured else 999997
        return {
            "item_no": item_no,
            "item_name": item_name,
            "volume_name": volume_name,
            "volume_number": volume_number,
            "chapter_number": chapter_number,
            "structured": structured,
        }

    def _split_chapter_fragment(self, text: str) -> tuple[str, str]:
        value = text.strip()
        match = CHAPTER_MARKER_RE.match(value)
        if match:
            return match.group(1).strip(), match.group(2).strip()
        bare_match = BARE_CHAPTER_RE.match(value)
        if bare_match:
            return bare_match.group("number"), bare_match.group("name").strip()
        match = CHAPTER_MARKER_RE.search(value)
        if match:
            return match.group(1).strip(), match.group(2).strip()
        return "", value

    def _chapter_fragment_sort_key(self, text: str) -> Optional[float]:
        match = CHAPTER_MARKER_RE.search(text)
        if not match:
            bare_match = BARE_CHAPTER_RE.match(text.strip())
            if bare_match:
                return float(int(bare_match.group("number")))
            return None
        marker = match.group(1)
        if marker in {"序章", "楔子", "引子"}:
            return 0
        if marker in {
            "尾声",
            "终章",
            "最终回",
            "终结篇",
            "大结局",
            "另一种结局",
        }:
            return 999999
        if marker.startswith("番外"):
            suffix = re.sub(r"\D", "", marker)
            return 100000 + (int(suffix) if suffix else 0)
        number_match = CHAPTER_NUMBER_RE.search(marker)
        if not number_match:
            return None
        return float(self._parse_number(number_match.group(1)))

    def _parse_number(self, value: str) -> int:
        if value.isdigit():
            return int(value)
        return self._parse_chinese_number(value)

    def _parse_chinese_number(self, value: str) -> int:
        if "万" in value:
            left, right = value.split("万", 1)
            left_number = self._parse_chinese_number(left) if left else 1
            right_number = self._parse_chinese_number(right) if right else 0
            return left_number * 10000 + right_number

        total = 0
        current = 0
        for character in value:
            if character in CHINESE_DIGITS:
                current = CHINESE_DIGITS[character]
            elif character in CHINESE_UNITS:
                unit = CHINESE_UNITS[character]
                total += (current or 1) * unit
                current = 0
        return total + current

    def _looks_like_chapters(self, posts: List[Dict[str, str]]) -> bool:
        matches = sum(
            1
            for post in posts
            if self._parse_title_structure(post["title"])["structured"]
        )
        return matches >= 2 and matches / len(posts) >= 0.6

    def _posts_to_chapters(
        self,
        posts: List[Dict[str, str]],
        book_title: str = "",
    ) -> List[AnalyzedChapter]:
        chapters = []
        for index, post in enumerate(posts, start=1):
            structure = self._parse_title_structure(
                post["title"],
                book_title,
            )
            chapters.append(
                AnalyzedChapter(
                    item_id=self._stable_item_id(post["url"]),
                    item_no=str(structure["item_no"])
                    or f"第{index}章",
                    item_name=str(structure["item_name"]),
                    volume_name=str(structure["volume_name"]),
                    sort_order=index,
                    content_url=post["url"],
                    published_at=post.get("published_at", ""),
                )
            )
        return chapters

    def _split_chapter_title(
        self,
        title: str,
        index: int,
        book_title: str = "",
    ) -> tuple[str, str]:
        structure = self._parse_title_structure(title, book_title)
        item_no = str(structure["item_no"]) or f"第{index}章"
        item_name = str(structure["item_name"])
        return item_no, item_name

    def extract_chapter(self, page) -> str:
        self._raise_if_verification(page)
        body = page.locator(".post-body, .entry-content, article").first
        try:
            body.wait_for(state="attached", timeout=20000)
        except Exception as exc:
            raise ScrapeError("未能识别 Blogger 章节正文") from exc

        paragraphs = body.locator("p").all_inner_texts()
        cleaned = []
        for paragraph in paragraphs:
            value = re.sub(r"[ \t\u3000]+", " ", paragraph).strip()
            if value:
                cleaned.append(value)
        if not cleaned:
            fallback = body.inner_text().strip()
            if fallback:
                cleaned.append(fallback)
        if not cleaned:
            raise ScrapeError("Blogger 章节正文为空")
        return "\n\n".join(cleaned)

    def _title_from_label(self, url: str) -> str:
        path = urlsplit(url).path
        marker = "/search/label/"
        if path.startswith(marker):
            return unquote(path[len(marker):]).strip()
        return ""

    def _title_from_post_url(self, url: str) -> str:
        slug = urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]
        return re.sub(r"\.html$", "", slug).replace("-", " ").strip() or "未命名"

    def _post_title(self, page) -> str:
        selectors = [
            ".post-title",
            ".entry-title",
            "h1",
        ]
        for selector in selectors:
            locator = page.locator(selector).first
            if locator.count():
                text = re.sub(r"\s+", " ", locator.inner_text()).strip()
                if text:
                    return text
        return ""

    def _stable_item_id(self, url: str) -> str:
        path = urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]
        return re.sub(r"\.html$", "", path) or url

