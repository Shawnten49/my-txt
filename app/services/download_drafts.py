from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional

from app.services.scraper.base import (
    AnalysisResult,
    AnalyzedChapter,
    BookCandidate,
)


class DraftError(Exception):
    pass


class DraftNotFoundError(DraftError):
    pass


@dataclass(frozen=True)
class AnalysisDraft:
    analysis_id: str
    title: str
    url: str
    final_url: str
    adapter: str
    analyzed_at: str
    expires_at: str
    chapters: List[AnalyzedChapter]
    parser_version: str = "1"
    entry_kind: str = "detail"
    book_candidates: List[BookCandidate] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    access_level: int = 0

    @property
    def chapter_count(self) -> int:
        return len(self.chapters)


@dataclass(frozen=True)
class ClaimedDraft:
    draft: AnalysisDraft
    claimed_path: Path


class DraftStore:
    _id_pattern = re.compile(r"^[a-f0-9]{32}$")

    def __init__(self, root: Path, ttl_seconds: int):
        self.root = root
        self.ttl_seconds = ttl_seconds
        self._process_lock = threading.Lock()

    def _path(self, analysis_id: str) -> Path:
        if not self._id_pattern.match(analysis_id):
            raise DraftNotFoundError("分析记录不存在")
        return self.root / f"{analysis_id}.json"

    def save(
        self,
        result: AnalysisResult,
        access_level: int = 0,
    ) -> AnalysisDraft:
        self.root.mkdir(parents=True, exist_ok=True)
        analysis_id = uuid.uuid4().hex
        now = datetime.now(timezone.utc)
        draft = AnalysisDraft(
            analysis_id=analysis_id,
            title=result.title,
            url=result.url,
            final_url=result.final_url,
            adapter=result.adapter,
            analyzed_at=now.isoformat(),
            expires_at=(now + timedelta(seconds=self.ttl_seconds)).isoformat(),
            chapters=result.chapters,
            parser_version=result.parser_version,
            entry_kind=result.entry_kind,
            book_candidates=result.book_candidates,
            warnings=result.warnings,
            access_level=access_level if access_level in {0, 1, 2} else 0,
        )
        payload = asdict(draft)
        path = self._path(analysis_id)
        file_descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{analysis_id}.", dir=str(self.root)
        )
        temporary_path = Path(temporary_name)
        try:
            with os.fdopen(file_descriptor, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
            os.replace(temporary_path, path)
            os.chmod(path, 0o600)
        finally:
            if temporary_path.exists():
                temporary_path.unlink()
        return draft

    def _load_path(self, path: Path) -> AnalysisDraft:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            expires_at = datetime.fromisoformat(payload["expires_at"])
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            if expires_at <= datetime.now(timezone.utc):
                path.unlink(missing_ok=True)
                raise DraftNotFoundError("分析结果已过期，请重新分析")
            chapters = [
                AnalyzedChapter(**chapter) for chapter in payload["chapters"]
            ]
            book_candidates = [
                BookCandidate(**candidate)
                for candidate in payload.get("book_candidates", [])
            ]
            return AnalysisDraft(
                analysis_id=payload["analysis_id"],
                title=payload["title"],
                url=payload["url"],
                final_url=payload["final_url"],
                adapter=payload["adapter"],
                analyzed_at=payload["analyzed_at"],
                expires_at=payload["expires_at"],
                chapters=chapters,
                parser_version=payload.get("parser_version", "1"),
                entry_kind=payload.get("entry_kind", "detail"),
                book_candidates=book_candidates,
                warnings=payload.get("warnings", []),
                access_level=payload.get("access_level", 0),
            )
        except DraftNotFoundError:
            raise
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise DraftError("分析结果文件损坏") from exc

    def load(self, analysis_id: str) -> AnalysisDraft:
        path = self._path(analysis_id)
        if not path.is_file():
            raise DraftNotFoundError("分析记录不存在或已被使用")
        return self._load_path(path)

    def claim(self, analysis_id: str) -> ClaimedDraft:
        with self._process_lock:
            path = self._path(analysis_id)
            if not path.is_file():
                raise DraftNotFoundError("分析记录不存在或已被使用")
            claimed_path = self.root / f"{analysis_id}.claimed"
            try:
                os.replace(path, claimed_path)
            except FileNotFoundError as exc:
                raise DraftNotFoundError("分析记录已被使用") from exc
            try:
                draft = self._load_path(claimed_path)
            except Exception:
                claimed_path.unlink(missing_ok=True)
                raise
            return ClaimedDraft(draft=draft, claimed_path=claimed_path)

    def restore(self, claimed: ClaimedDraft) -> None:
        destination = self._path(claimed.draft.analysis_id)
        if claimed.claimed_path.exists():
            os.replace(claimed.claimed_path, destination)

    def discard(self, claimed: ClaimedDraft) -> None:
        claimed.claimed_path.unlink(missing_ok=True)

    def delete(self, analysis_id: str) -> None:
        self._path(analysis_id).unlink(missing_ok=True)

