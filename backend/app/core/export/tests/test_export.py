"""Export: CSV/ZIP writer, download endpoint (access), ``app export`` CLI."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import zipfile
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import Settings
from app.core.export.plugin import _run as export_cli
from app.core.export.service import table_csv
from app.plugins import CliContext
from tests.helpers import create_person, make_pdf, upload


def test_table_csv_format() -> None:
    data = table_csv([{"a": 1, "b": None, "c": {"x": [1, 2]}, "d": True}, {"a": 2, "e": "Zeile, mit Komma"}])
    text = data.decode("utf-8")
    assert text.startswith("﻿")
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    assert rows[0] == ["a", "b", "c", "d", "e"]
    assert rows[1] == ["1", "", '{"x":[1,2]}', "true", ""]
    assert rows[2][4] == "Zeile, mit Komma"


def test_download_zip_with_documents(admin_client: TestClient, person: dict, app: FastAPI, settings: Settings) -> None:
    other = create_person(admin_client, "Ben Beispiel")
    pdf = make_pdf([["Exportbefund"]])
    upload(admin_client, person["id"], pdf, "a.pdf", title="Export A")
    upload(admin_client, other["id"], make_pdf([["Nicht exportieren"]]), "b.pdf")
    admin_client.post("/api/v1/notes", json={"targetType": "person", "targetId": person["id"], "text": "Notiz A"})

    response = admin_client.get(
        "/api/v1/export/download", params={"person_id": person["id"], "format": "zip", "include_documents": True}
    )
    assert response.status_code == 200 and response.headers["content-type"] == "application/zip"
    assert "gesundheitsakte-export-anna-beispiel-" in response.headers["content-disposition"]
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    names = set(archive.namelist())
    assert {"manifest.json", "data.json", "LIESMICH.txt", "csv/documents/document.csv", "csv/notes/note.csv"} <= names
    manifest = json.loads(archive.read("manifest.json"))
    assert manifest["format"] == "gesundheitsakte-export" and manifest["person"]["slug"] == "anna-beispiel"
    for entry in manifest["files"]:
        assert hashlib.sha256(archive.read(entry["path"])).hexdigest() == entry["sha256"]
    documents = [n for n in names if n.startswith("documents/")]
    assert len(documents) == 1 and archive.read(documents[0]) == pdf
    data = json.loads(archive.read("data.json"))
    assert [d["title"] for d in data["modules"]["documents"]["document"]] == ["Export A"]
    assert "Ben Beispiel" not in archive.read("csv/persons/person.csv").decode("utf-8")
    assert not list((settings.data_dir / "tmp").glob("export-*"))  # temp file removed after sending


def test_download_formats_and_access(admin_client: TestClient, member_client: TestClient, person: dict, grant) -> None:
    as_json = admin_client.get("/api/v1/export/download", params={"person_id": person["id"], "format": "json"})
    assert as_json.headers["content-type"] == "application/json" and as_json.json()["person_id"] == person["id"]
    as_csv = admin_client.get("/api/v1/export/download", params={"person_id": person["id"], "format": "csv"})
    names = zipfile.ZipFile(io.BytesIO(as_csv.content)).namelist()
    assert "data.json" not in names and "csv/persons/person.csv" in names
    everything = admin_client.get("/api/v1/export/download")
    assert everything.status_code == 200
    assert member_client.get("/api/v1/export/download").status_code == 403
    assert member_client.get("/api/v1/export/download", params={"person_id": person["id"]}).status_code == 403
    grant(person["id"], "read")
    assert member_client.get("/api/v1/export/download", params={"person_id": person["id"]}).status_code == 200


def test_export_cli(admin_client: TestClient, person: dict, app: FastAPI, settings: Settings, tmp_path: Path) -> None:
    upload(admin_client, person["id"], make_pdf(), "a.pdf")
    ctx = CliContext(settings=settings, registry=app.state.registry)
    try:
        out = tmp_path / "exports"
        args = argparse.Namespace(person="anna-beispiel", format="zip", out=out, documents=True)
        assert export_cli(args, ctx) == 0
        files = list(out.glob("gesundheitsakte-export-anna-beispiel-*.zip"))
        assert len(files) == 1
        assert any(n.startswith("documents/") for n in zipfile.ZipFile(files[0]).namelist())
        target = tmp_path / "alle.json"
        assert export_cli(argparse.Namespace(person=None, format="json", out=target, documents=False), ctx) == 0
        assert json.loads(target.read_text(encoding="utf-8"))["person_id"] is None
        assert export_cli(argparse.Namespace(person="niemand", format="json", out=target, documents=False), ctx) == 1
        assert export_cli(argparse.Namespace(person=None, format="json", out=target, documents=True), ctx) == 1
    finally:
        if ctx._db is not None:
            ctx._db.dispose()
