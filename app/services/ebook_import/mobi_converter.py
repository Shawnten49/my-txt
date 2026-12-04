from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Tuple

from app.config import Settings
from app.services.ebook_import.types import (
    EbookConversionError,
    EbookDrmError,
)


def _calibre_executable(settings: Settings) -> str:
    configured = Path(settings.calibre_executable).expanduser()
    if configured.is_file():
        return str(configured)
    discovered = shutil.which("ebook-convert")
    return discovered or ""


def convert_mobi_to_epub(
    source: Path,
    workspace: Path,
    settings: Settings,
) -> Tuple[Path, str]:
    workspace.mkdir(parents=True, exist_ok=True)
    output = workspace / "converted.epub"
    calibre = _calibre_executable(settings)
    calibre_error = ""
    if calibre:
        try:
            completed = subprocess.run(
                [calibre, str(source), str(output)],
                check=False,
                capture_output=True,
                text=True,
                timeout=300,
            )
            if completed.returncode == 0 and output.is_file():
                return output, ""
            calibre_error = (
                completed.stderr or completed.stdout or ""
            )[-2000:]
            if "drm" in calibre_error.lower():
                raise EbookDrmError(
                    "该 MOBI/AZW3 文件受 DRM 保护，无法转换"
                )
        except subprocess.TimeoutExpired as exc:
            calibre_error = "Calibre 转换超时"
        except EbookDrmError:
            raise

    try:
        import mobi

        tempdir, extracted_path = mobi.extract(str(source))
        try:
            extracted = Path(extracted_path)
            if extracted.suffix.lower() == ".epub":
                shutil.copyfile(extracted, output)
                return output, calibre_error
            if extracted.suffix.lower() in {".html", ".htm"}:
                html_output = workspace / "converted.html"
                shutil.copyfile(extracted, html_output)
                return html_output, calibre_error
            raise EbookConversionError(
                f"MOBI 解包结果为 {extracted.suffix or '未知格式'}，"
                "暂不支持作为小说正文"
            )
        finally:
            shutil.rmtree(tempdir, ignore_errors=True)
    except EbookDrmError:
        raise
    except EbookConversionError:
        raise
    except Exception as exc:
        reason = calibre_error or str(exc)
        if "drm" in reason.lower() or "encrypt" in reason.lower():
            raise EbookDrmError(
                "该 MOBI/AZW3 文件受 DRM 保护，无法转换"
            ) from exc
        raise EbookConversionError(
            f"MOBI/AZW3 转换失败：{reason[:500]}"
        ) from exc

