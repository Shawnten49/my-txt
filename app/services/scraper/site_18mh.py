from __future__ import annotations

import hashlib
import re
from urllib.parse import urljoin, urlsplit, urlunsplit

from app.services.scraper.base import (
    AnalysisResult,
    AnalyzedChapter,
    ScrapeError,
)


class Site18MHAdapter:
    name = "18mh"
    version = "3"
    supported_hosts = {"18mh.net", "www.18mh.net"}

    def supports(self, url: str) -> bool:
        return (urlsplit(url).hostname or "").lower() in self.supported_hosts

    def normalize_entry_url(self, url: str) -> str:
        parts = urlsplit(url)
        match = re.match(
            r"^/novel_chapter/(\d+)(?:/|$)",
            parts.path,
        )
        if not match:
            return url
        return urlunsplit(
            (
                parts.scheme,
                parts.netloc,
                f"/novel/detail/{match.group(1)}",
                "",
                "",
            )
        )

    def analyze(self, page, url: str) -> AnalysisResult:
        heading = page.locator("h1").first
        heading.wait_for(state="visible", timeout=15000)
        title = re.sub(r"\s+", " ", heading.inner_text()).strip()
        if not title:
            raise ScrapeError("未能从页面中识别小说标题")

        links = page.locator(".jm-dt-chap a.jm-dt-ch")
        try:
            links.first.wait_for(state="attached", timeout=20000)
        except Exception as exc:
            raise ScrapeError("未能识别章节列表，来源站点结构可能已经变化") from exc

        raw_chapters = links.evaluate_all(
            """nodes => nodes.map((node, index) => {
                const clean = value => (value || '').replace(/\\s+/g, ' ').trim();
                const volume = node.closest('.jm-dt-vol');
                const volumeButton = volume ? volume.querySelector('button') : null;
                const volumeText = volumeButton ? clean(volumeButton.innerText).split(' ')[0] : '';
                return {
                    href: node.getAttribute('href') || '',
                    itemId: node.getAttribute('data-chapter-no') || '',
                    itemNo: clean(node.querySelector('.jm-dt-ch__no')?.innerText),
                    itemName: clean(node.querySelector('.jm-dt-ch__t')?.innerText),
                    volumeName: volumeText,
                    index: index + 1
                };
            })"""
        )
        if not raw_chapters:
            raise ScrapeError("目录页没有解析到任何章节")

        chapters = []
        seen_ids = set()
        seen_urls = set()
        duplicate_ids = 0
        for offset, raw in enumerate(raw_chapters, start=1):
            href = (raw.get("href") or "").strip()
            if not href:
                continue
            content_url = urljoin(page.url, href)
            content_path = urlsplit(content_url).path
            path_match = re.search(r"/([^/]+?)(?:\.html?)?$", content_path)
            chapter_url_match = re.search(
                r"/novel_chapter/\d+/(\d+)\.html?$",
                content_path,
            )
            item_id = (
                chapter_url_match.group(1)
                if chapter_url_match
                else (raw.get("itemId") or "").strip()
            )
            if not item_id and path_match:
                item_id = path_match.group(1)
            if not item_id:
                item_id = str(offset)
            if item_id in seen_ids:
                if content_url in seen_urls:
                    continue
                duplicate_ids += 1
                suffix = hashlib.sha1(
                    content_url.encode("utf-8")
                ).hexdigest()[:8]
                item_id = f"{item_id}-{suffix}"
            if content_url in seen_urls:
                continue
            seen_ids.add(item_id)
            seen_urls.add(content_url)
            item_no = (raw.get("itemNo") or "").strip() or f"第{offset}章"
            chapters.append(
                AnalyzedChapter(
                    item_id=item_id,
                    item_no=item_no,
                    item_name=(raw.get("itemName") or "").strip(),
                    volume_name=(raw.get("volumeName") or "").strip(),
                    sort_order=offset,
                    content_url=content_url,
                )
            )

        if not chapters:
            raise ScrapeError("目录页没有有效章节")
        return AnalysisResult(
            title=title,
            url=url,
            final_url=page.url,
            adapter=self.name,
            chapters=chapters,
            parser_version=self.version,
            entry_kind="detail",
            warnings=(
                [f"目录中有 {duplicate_ids} 个重复章节 ID，已生成稳定唯一标识"]
                if duplicate_ids
                else []
            ),
        )

    def extract_chapter(self, page) -> str:
        content = page.locator(".article.jm-rd-text").first
        try:
            content.wait_for(state="attached", timeout=20000)
        except Exception as exc:
            raise ScrapeError("未能识别章节正文容器") from exc

        paragraphs = content.locator("p").all_inner_texts()
        cleaned = []
        for paragraph in paragraphs:
            value = re.sub(r"[ \t\u3000]+", " ", paragraph).strip()
            if value:
                cleaned.append(value)
        if not cleaned:
            fallback = content.inner_text().strip()
            if fallback:
                cleaned.append(fallback)
        if not cleaned:
            raise ScrapeError("章节正文为空")
        return "\n\n".join(cleaned)

