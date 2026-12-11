"""Synthetic test data helpers - never real health data (CLAUDE.md "Harte Regeln").

Importable from every test (``from tests.helpers import make_pdf``), including module tests under
``app/modules/<name>/tests/``.
"""

from __future__ import annotations

import io
import sqlite3
from collections.abc import Sequence
from pathlib import Path

from fastapi.testclient import TestClient

ORIGIN = "http://127.0.0.1:8000"
PASSWORD = "synthetic-pass-123"


def make_pdf(pages: Sequence[Sequence[str]] | None = None, *, title: str = "Synthetischer Befund") -> bytes:
    """A text-layer PDF (reportlab). ``pages`` = lines per page."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    pages = pages or [["Synthetisches Labor GmbH", "Hämoglobin 14,2 g/dl 12,0 - 16,0", "Leukozyten 6,1 Tsd/µl"]]
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    pdf.setTitle(title)
    for lines in pages:
        y = 800
        for line in lines:
            pdf.drawString(72, y, line)
            y -= 18
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def make_scanned_pdf() -> bytes:
    """A PDF without text layer (an image only) - simulates a scan."""
    from PIL import Image, ImageDraw
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    image = Image.new("RGB", (600, 800), "white")
    ImageDraw.Draw(image).text((40, 40), "SCAN 123", fill="black")
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    pdf.drawImage(ImageReader(image), 0, 0, width=A4[0], height=A4[1])
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def make_png(width: int = 64, height: int = 48) -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (200, 220, 240)).save(buffer, "PNG")
    return buffer.getvalue()


def login(client: TestClient, username: str, password: str = PASSWORD) -> None:
    response = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text


def create_person(client: TestClient, name: str = "Anna Beispiel", **extra: object) -> dict:
    response = client.post("/api/v1/persons", json={"displayName": name, **extra})
    assert response.status_code == 201, response.text
    return response.json()


def upload(client: TestClient, person_id: str, data: bytes, filename: str = "befund.pdf", **form: str) -> dict:
    mime = "application/pdf" if filename.endswith(".pdf") else "image/png"
    response = client.post(
        "/api/v1/documents",
        data={"person_id": person_id, "kind": form.pop("kind", "lab_report"), **form},
        files={"file": (filename, data, mime)},
    )
    assert response.status_code in (200, 201), response.text
    return response.json()


def other_connection_can_write(db_path: Path) -> bool:
    """What a concurrent upload sees: can another connection start a write transaction right now (0.2 s wait)?
    For the tests of "no write lock across slow work" (docs/architecture.md)."""
    connection = sqlite3.connect(db_path, timeout=0.2)
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.rollback()
        return True
    except sqlite3.OperationalError:
        return False
    finally:
        connection.close()
