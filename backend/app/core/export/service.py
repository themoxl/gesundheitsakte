"""Structured export (plan.md §5 "Kein Lock-in"): JSON, CSV per table, ZIP with optional original files.

``run_export(session, registry, person_id)``            ``{module: {table: rows}}`` from every ExportProvider
``write_export(session, registry, out, fmt, ...)``     write ``json`` (one file), ``csv`` or ``zip`` (archive)

Archive layout::

    manifest.json              format, version, time, person, row counts, sha256 of every file
    data.json                  the complete export (same as format json)       [zip]
    csv/<module>/<table>.csv   one CSV per table (UTF-8 with BOM, comma)       [zip, csv]
    documents/<library path>   originals of the exported documents             [zip with documents]
    LIESMICH.txt               short explanation
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import __version__
from app.core.documents.models import Document
from app.core.export.contract import UserScopedExportProvider
from app.core.persons.models import Person
from app.db import session_settings, utcnow
from app.plugins import Registry
from app.schemas import ApiModel

log = logging.getLogger(__name__)

ExportFormat = Literal["json", "csv", "zip"]
EXPORT_FORMAT_ID = "gesundheitsakte-export"
BOM = chr(0xFEFF)
README = """Gesundheitsakte – Export
========================

data.json      alle strukturierten Daten (JSON, Feldnamen wie in der Datenbank)
csv/           eine CSV-Datei pro Tabelle (UTF-8, Komma als Trenner)
documents/     die Originaldateien (nur wenn beim Export ausgewählt), Pfade wie im Datenordner
manifest.json  Zeitpunkt, Person, Zeilenzahlen und SHA-256-Prüfsummen aller Dateien

Der Export enthält Gesundheitsdaten. Bewahre ihn sicher auf.
"""


class ExportBundle(ApiModel):
    version: str
    exported_at: datetime
    person_id: str | None
    modules: dict[str, dict[str, list[dict[str, Any]]]]


def run_export(
    session: Session, registry: Registry, person_id: str | None, *, user_id: str | None = None
) -> ExportBundle:
    """Collect every ExportProvider's tables: ``{module: {table: rows}}``."""
    modules: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for provider in registry.export_providers:
        if person_id is not None and user_id is not None and isinstance(provider, UserScopedExportProvider):
            tables = provider.export_for_user(session, person_id, user_id)
        else:
            tables = provider.export(session, person_id)
        modules.setdefault(provider.module, {}).update(tables)
    return ExportBundle(version=__version__, exported_at=utcnow(), person_id=person_id, modules=modules)


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, dict | list):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return str(value)


def table_csv(rows: list[dict[str, Any]]) -> bytes:
    """Rows -> CSV bytes (UTF-8 with BOM so spreadsheet apps detect the encoding)."""
    columns: list[str] = []
    for row in rows:
        for key in row:
            if key not in columns:
                columns.append(key)
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow([_cell(row.get(c)) for c in columns])
    return (BOM + buffer.getvalue()).encode("utf-8")


def bundle_json(bundle: ExportBundle) -> bytes:
    return json.dumps(bundle.model_dump(mode="json", by_alias=False), ensure_ascii=False, indent=2).encode("utf-8")


def _safe(name: str) -> str:
    return "".join(c if c.isalnum() or c in "-_." else "_" for c in name) or "x"


@dataclass
class ExportResult:
    path: Path
    format: str
    tables: int
    rows: int
    documents: int = 0
    files: list[dict[str, Any]] = field(default_factory=list)


class _Archive:
    def __init__(self, path: Path) -> None:
        self.zip = zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True)
        self.files: list[dict[str, Any]] = []

    def add_bytes(self, name: str, data: bytes) -> None:
        self.zip.writestr(name, data)
        self.files.append({"path": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()})

    def add_file(self, name: str, source: Path) -> None:
        hasher = hashlib.sha256()
        with source.open("rb") as handle:
            while chunk := handle.read(1024 * 1024):
                hasher.update(chunk)
        compress = (
            zipfile.ZIP_STORED
            if source.suffix.lower() in {".pdf", ".png", ".jpg", ".jpeg", ".webp"}
            else zipfile.ZIP_DEFLATED
        )
        self.zip.write(source, name, compress_type=compress)
        self.files.append({"path": name, "size": source.stat().st_size, "sha256": hasher.hexdigest()})

    def close(self, manifest: dict[str, Any]) -> None:
        manifest["files"] = self.files
        self.zip.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        self.zip.close()


def write_export(
    session: Session,
    registry: Registry,
    out: Path,
    fmt: ExportFormat = "zip",
    *,
    person_id: str | None = None,
    include_documents: bool = False,
    user_id: str | None = None,
) -> ExportResult:
    """Write the export to ``out`` (file path). ``person_id=None`` = all persons."""
    bundle = run_export(session, registry, person_id, user_id=user_id)
    out.parent.mkdir(parents=True, exist_ok=True)
    tables = sum(len(t) for t in bundle.modules.values())
    rows = sum(len(r) for t in bundle.modules.values() for r in t.values())
    if fmt == "json":
        out.write_bytes(bundle_json(bundle))
        return ExportResult(path=out, format=fmt, tables=tables, rows=rows)

    person = session.get(Person, person_id) if person_id else None
    archive = _Archive(out)
    documents = 0
    try:
        archive.add_bytes("LIESMICH.txt", README.encode("utf-8"))
        if fmt == "zip":
            archive.add_bytes("data.json", bundle_json(bundle))
        for module, module_tables in sorted(bundle.modules.items()):
            for table, table_rows in sorted(module_tables.items()):
                archive.add_bytes(f"csv/{_safe(module)}/{_safe(table)}.csv", table_csv(table_rows))
        if fmt == "zip" and include_documents:
            data_dir = session_settings(session).data_dir
            query = select(Document).order_by(Document.created_at)
            if person_id:
                query = query.where(Document.person_id == person_id)
            for document in session.scalars(query):
                source = data_dir / document.file_path
                if source.is_file():
                    archive.add_file(f"documents/{document.file_path}", source)
                    documents += 1
    except BaseException:
        archive.zip.close()
        out.unlink(missing_ok=True)
        raise
    manifest = {
        "format": EXPORT_FORMAT_ID,
        "version": 1,
        "app_version": __version__,
        "exported_at": bundle.exported_at.isoformat(),
        "person": {"id": person.id, "slug": person.slug, "display_name": person.display_name} if person else None,
        "include_documents": include_documents and fmt == "zip",
        "tables": {m: {t: len(r) for t, r in mt.items()} for m, mt in bundle.modules.items()},
    }
    archive.close(manifest)
    log.info("Export written (%s, %d tables, %d rows, %d documents)", fmt, tables, rows, documents)
    return ExportResult(path=out, format=fmt, tables=tables, rows=rows, documents=documents, files=archive.files)


def export_filename(person: Person | None, fmt: ExportFormat, now: datetime | None = None) -> str:
    stamp = (now or utcnow()).strftime("%Y%m%d-%H%M%S")
    who = person.slug if person else "alle"
    suffix = "json" if fmt == "json" else "zip"
    extra = "-csv" if fmt == "csv" else ""
    return f"gesundheitsakte-export-{who}{extra}-{stamp}.{suffix}"
