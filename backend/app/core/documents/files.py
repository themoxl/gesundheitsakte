"""File handling for documents: type sniffing, library paths, rendering (pypdfium2), text layer (pdfplumber).

pypdfium2 is not thread-safe: every pdfium call goes through ``PDFIUM_LOCK``.
"""

from __future__ import annotations

import os
import re
import stat
import threading
import urllib.parse
from datetime import date
from pathlib import Path

from app.core.documents.contract import KIND_FILE_LABEL, PageText, TextExtraction, TextSourceInput, Word
from app.text import slugify

PDFIUM_LOCK = threading.RLock()

MIME_EXT = {
    "application/pdf": "pdf",
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "image/tiff": "tif",
}
INLINE_MIMES = frozenset(MIME_EXT)


def sniff_mime(head: bytes) -> str | None:
    """Detect the type from magic bytes; ``None`` = not allowed as document."""
    if head.startswith(b"%PDF-"):
        return "application/pdf"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head[:4] in (b"II*\x00", b"MM\x00*"):
        return "image/tiff"
    return None


def library_relpath(person_slug: str, kind: str, when: date, label: str, short_id: str, mime: str) -> str:
    """``library/<person>/<year>/<date>_<kind>_<slug>_<shortid>.<ext>`` (POSIX, relative to DATA_DIR)."""
    ext = MIME_EXT.get(mime, "bin")
    name = f"{when.isoformat()}_{KIND_FILE_LABEL.get(kind, 'dokument')}_{slugify(label, 40, 'dokument')}_{short_id}"
    return f"library/{person_slug}/{when.year}/{name}.{ext}"


def make_read_only(path: Path) -> None:
    path.chmod(stat.S_IREAD | stat.S_IRGRP)


def remove_file(path: Path) -> None:
    if path.exists():
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        path.unlink()


def content_disposition(filename: str, inline: bool) -> str:
    """RFC 6266 header with ASCII fallback and UTF-8 ``filename*`` (no quotes/newlines injected)."""
    fallback = re.sub(r"[^A-Za-z0-9._-]+", "_", filename).strip("._") or "dokument"
    quoted = urllib.parse.quote(filename, safe="")
    kind = "inline" if inline else "attachment"
    return f"{kind}; filename=\"{fallback}\"; filename*=UTF-8''{quoted}"


# --- PDF ------------------------------------------------------------------------------------------
def pdf_page_count(path: Path) -> int:
    import pypdfium2 as pdfium

    with PDFIUM_LOCK:
        pdf = pdfium.PdfDocument(str(path))
        try:
            return len(pdf)
        finally:
            pdf.close()


def render_pdf_page(path: Path, page_no: int, dpi: int, out: Path) -> Path:
    import pypdfium2 as pdfium

    out.parent.mkdir(parents=True, exist_ok=True)
    with PDFIUM_LOCK:
        pdf = pdfium.PdfDocument(str(path))
        try:
            page = pdf[page_no - 1]
            bitmap = page.render(scale=dpi / 72)  # pyright: ignore[reportArgumentType]
            image = bitmap.to_pil()
            page.close()
        finally:
            pdf.close()
    tmp = out.with_suffix(".tmp")
    image.save(tmp, "PNG")
    os.replace(tmp, out)
    return out


def render_image_file(path: Path, dpi: int, out: Path) -> Path:
    """Images are converted to PNG (``dpi`` ignored; EXIF orientation applied)."""
    from PIL import Image, ImageOps

    out.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(path) as image:
        image = ImageOps.exif_transpose(image)
        if image.mode not in ("RGB", "L", "RGBA"):
            image = image.convert("RGB")
        tmp = out.with_suffix(".tmp")
        image.save(tmp, "PNG")
    os.replace(tmp, out)
    return out


class PdfTextLayerSource:
    """Core text source: the PDF's own text layer via pdfplumber (words with coordinates)."""

    name = "text_layer"
    priority = 10

    def supports(self, doc: TextSourceInput) -> bool:
        return doc.mime == "application/pdf"

    def extract(self, doc: TextSourceInput) -> TextExtraction | None:
        import pdfplumber

        pages: list[PageText] = []
        with pdfplumber.open(str(doc.path)) as pdf:
            for number, page in enumerate(pdf.pages, start=1):
                width, height = float(page.width), float(page.height)
                words = [
                    Word(
                        text=w["text"],
                        x0=round(float(w["x0"]) / width, 5),
                        y0=round(float(w["top"]) / height, 5),
                        x1=round(float(w["x1"]) / width, 5),
                        y1=round(float(w["bottom"]) / height, 5),
                    )
                    for w in page.extract_words(keep_blank_chars=False, use_text_flow=True)
                ]
                text = page.extract_text() or ""
                pages.append(PageText(page_no=number, text=text, words=words, width=width, height=height))
        return TextExtraction(source=self.name, pages=pages)
