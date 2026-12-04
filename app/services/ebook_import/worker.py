from __future__ import annotations

import logging
import threading
import uuid
from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.models import EbookImport, EbookImportStatus, utc_now
from app.services.ebook_import.analyzer import EbookAnalyzer
from app.services.ebook_import.importer import EbookGenerator


logger = logging.getLogger(__name__)


class EbookImportWorker:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        settings: Settings,
    ):
        self.session_factory = session_factory
        self.settings = settings
        self.analyzer = EbookAnalyzer(settings)
        self.generator = EbookGenerator(settings)
        self.worker_id = uuid.uuid4().hex
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self.recover()
        self._thread = threading.Thread(
            target=self._run,
            name="ebook-import-worker",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=12)

    def recover(self) -> None:
        now = utc_now()
        with self.session_factory() as session:
            session.execute(
                update(EbookImport)
                .where(EbookImport.status == EbookImportStatus.ANALYZING)
                .values(
                    status=EbookImportStatus.QUEUED_ANALYSIS,
                    run_token=None,
                    status_message="服务重启后恢复预分析",
                    updated_at=now,
                )
            )
            session.execute(
                update(EbookImport)
                .where(EbookImport.status == EbookImportStatus.GENERATING)
                .values(
                    status=EbookImportStatus.AWAITING_CONFIRMATION,
                    run_token=None,
                    status_message="服务重启后恢复等待生成",
                    updated_at=now,
                )
            )
            session.commit()

    def _run(self) -> None:
        while not self._stop_event.is_set():
            if not self.run_once():
                self._stop_event.wait(self.settings.ebook_import_poll_seconds)

    def run_once(self) -> bool:
        analyze_id = self._claim_analysis()
        if analyze_id is not None:
            with self.session_factory() as session:
                self.analyzer.analyze(session, analyze_id)
            return True

        generate_id = self._next_generation()
        if generate_id is not None:
            with self.session_factory() as session:
                self.generator.generate(session, generate_id)
            return True
        return False

    def _claim_analysis(self) -> Optional[int]:
        with self.session_factory() as session:
            for _attempt in range(5):
                job_id = session.scalar(
                    select(EbookImport.id)
                    .where(
                        EbookImport.status
                        == EbookImportStatus.QUEUED_ANALYSIS
                    )
                    .order_by(EbookImport.id)
                    .limit(1)
                )
                if job_id is None:
                    return None
                token = uuid.uuid4().hex
                changed = session.execute(
                    update(EbookImport)
                    .where(
                        EbookImport.id == job_id,
                        EbookImport.status
                        == EbookImportStatus.QUEUED_ANALYSIS,
                    )
                    .values(
                        status=EbookImportStatus.ANALYZING,
                        progress=5,
                        status_message="正在预分析电子书",
                        run_token=token,
                        error_msg="",
                        updated_at=utc_now(),
                    )
                )
                session.commit()
                if changed.rowcount == 1:
                    return job_id
        return None

    def _next_generation(self) -> Optional[int]:
        with self.session_factory() as session:
            return session.scalar(
                select(EbookImport.id)
                .where(EbookImport.status == EbookImportStatus.GENERATING)
                .order_by(EbookImport.id)
                .limit(1)
            )

