"""OCR text source (``ocr``, priority 50) based on OCRmyPDF + Tesseract.

OCRmyPDF is an optional extra (``uv sync --extra ocr``; it also needs Tesseract and, for PDF input,
Ghostscript). The source runs it as a **subprocess** (``python -m ocrmypdf`` if importable, else an
``ocrmypdf`` executable on PATH) so a crash or hang never takes the worker thread down. Missing tool ->
:class:`TextSourceUnavailable` -> the next source (e.g. a vision model) is tried.

The OCR result is a *derived* PDF (``derived/<person>/<document>/ocr-<lang>.pdf``, the original is never
touched). Its text layer is read back with pdfplumber, which yields text and normalised word boxes exactly
like the ``text_layer`` source.
"""

from __future__ import annotations

import contextvars
import importlib.util
import logging
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from app.core.documents.contract import PageText, TextExtraction, TextSourceInput, TextSourceUnavailable, Word

log = logging.getLogger(__name__)

OCR_MIMES = frozenset({"application/pdf", "image/png", "image/jpeg", "image/tiff", "image/webp"})
EXIT_MISSING_DEPENDENCY = 3
EXIT_ALREADY_DONE = 6


@dataclass(frozen=True)
class OcrOptions:
    enabled: bool = True
    languages: str = "deu+eng"
    timeout_base: int = 120  # seconds
    timeout_per_page: int = 60
    derived_dir: Path | None = None  # derived/<person>/<document> (set per job)


# Set by the documents processing job (it has the session/settings; TextSourceInput does not).
DEFAULT_OCR_OPTIONS = OcrOptions()
OCR_OPTIONS: contextvars.ContextVar[OcrOptions] = contextvars.ContextVar("ocr_options", default=DEFAULT_OCR_OPTIONS)


def ocr_command() -> list[str] | None:
    """Command prefix for OCRmyPDF or ``None`` if it is not installed (tests monkeypatch this)."""
    if importlib.util.find_spec("ocrmypdf") is not None:
        return [sys.executable, "-m", "ocrmypdf"]
    exe = shutil.which("ocrmypdf")
    return [exe] if exe else None


def ocr_available() -> bool:
    return ocr_command() is not None


def read_pdf_words(path: Path, source: str) -> TextExtraction:
    """Text + normalised word boxes of every page of ``path`` (pdfplumber)."""
    import pdfplumber

    pages: list[PageText] = []
    with pdfplumber.open(str(path)) as pdf:
        for number, page in enumerate(pdf.pages, start=1):
            width, height = float(page.width), float(page.height)
            words = [
                Word(
                    text=w["text"],
                    x0=round(min(max(float(w["x0"]) / width, 0.0), 1.0), 5),
                    y0=round(min(max(float(w["top"]) / height, 0.0), 1.0), 5),
                    x1=round(min(max(float(w["x1"]) / width, 0.0), 1.0), 5),
                    y1=round(min(max(float(w["bottom"]) / height, 0.0), 1.0), 5),
                )
                for w in page.extract_words(keep_blank_chars=False, use_text_flow=True)
            ]
            pages.append(
                PageText(page_no=number, text=page.extract_text() or "", words=words, width=width, height=height)
            )
    return TextExtraction(source=source, pages=pages)


class OcrMyPdfSource:
    name = "ocr"
    priority = 50

    def supports(self, doc: TextSourceInput) -> bool:
        return doc.mime in OCR_MIMES and OCR_OPTIONS.get().enabled

    def _input_file(self, doc: TextSourceInput, workdir: Path) -> tuple[Path, list[str]]:
        """OCRmyPDF reads PDF, PNG, JPEG, TIFF. WebP is converted to PNG first; images need a DPI."""
        if doc.mime == "application/pdf":
            return doc.path, []
        if doc.mime == "image/webp":
            from PIL import Image

            converted = workdir / "ocr-input.png"
            with Image.open(doc.path) as image:
                image.convert("RGB").save(converted, "PNG")
            return converted, ["--image-dpi", "300"]
        return doc.path, ["--image-dpi", "300"]

    def extract(self, doc: TextSourceInput) -> TextExtraction | None:
        options = OCR_OPTIONS.get()
        command = ocr_command()
        if command is None or not options.enabled:
            raise TextSourceUnavailable("ocrmypdf not installed")
        workdir = options.derived_dir or doc.path.parent
        workdir.mkdir(parents=True, exist_ok=True)
        languages = "".join(c for c in options.languages if c.isalnum() or c in "+_") or "eng"
        output = workdir / f"ocr-{languages}.pdf"
        if not output.exists():
            source, extra = self._input_file(doc, workdir)
            tmp = output.with_suffix(".tmp.pdf")
            args = [
                *command,
                "--force-ocr",
                "--rotate-pages",
                "--output-type",
                "pdf",
                "--optimize",
                "0",
                "--quiet",
                "-l",
                languages,
                *extra,
                str(source),
                str(tmp),
            ]
            timeout = options.timeout_base + options.timeout_per_page * max(doc.page_count, 1)
            env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
            try:
                result = subprocess.run(  # noqa: S603 - fixed command, no shell
                    args, capture_output=True, timeout=timeout, check=False, env=env
                )
            except FileNotFoundError as exc:
                raise TextSourceUnavailable("ocrmypdf not executable") from exc
            except subprocess.TimeoutExpired as exc:
                tmp.unlink(missing_ok=True)
                raise RuntimeError("ocr timed out") from exc
            if result.returncode == EXIT_MISSING_DEPENDENCY:
                tmp.unlink(missing_ok=True)
                raise TextSourceUnavailable("ocr dependency missing (tesseract/ghostscript/language)")
            if result.returncode not in (0, EXIT_ALREADY_DONE) or not tmp.exists():
                tmp.unlink(missing_ok=True)
                # stderr may contain document text -> never log it at INFO
                log.debug("ocrmypdf stderr: %s", result.stderr[-2000:])
                raise RuntimeError(f"ocrmypdf exit code {result.returncode}")
            os.replace(tmp, output)
        extraction = read_pdf_words(output, self.name)
        log.info("OCR finished for document %s (%d pages)", doc.document_id, len(extraction.pages))
        return extraction
