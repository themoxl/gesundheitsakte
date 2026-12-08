from __future__ import annotations

import contextlib
import logging
import time
from pathlib import Path

from fastapi import APIRouter, Query
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from app.core.auth import CurrentUser, require_person_access
from app.core.auth.deps import require_admin
from app.core.documents.files import content_disposition
from app.core.export.service import ExportBundle, ExportFormat, export_filename, run_export, write_export
from app.db import SessionDep, new_id, session_settings
from app.deps import RegistryDep

router = APIRouter()
log = logging.getLogger(__name__)

__all__ = ["ExportBundle", "router", "run_export"]


def _remove_stale_exports(tmp_dir: Path, max_age_seconds: int = 3600) -> None:
    """Exports are deleted after sending; leftovers of aborted downloads go after an hour."""
    cutoff = time.time() - max_age_seconds
    for path in tmp_dir.glob("export-*"):
        with contextlib.suppress(OSError):
            if path.stat().st_mtime < cutoff:
                path.unlink()


@router.get("", response_model=ExportBundle)
def export_json(user: CurrentUser, session: SessionDep, registry: RegistryDep, person_id: str | None = None):
    """Structured export as JSON. ``person_id`` omitted = everything (admins only)."""
    if person_id is None:
        require_admin(user)
    else:
        require_person_access(session, user, person_id)
    return run_export(session, registry, person_id, user_id=user.id)


@router.get(
    "/download",
    response_class=FileResponse,
    responses={200: {"content": {"application/zip": {}, "application/json": {}}, "description": "Export file"}},
)
def export_download(
    user: CurrentUser,
    session: SessionDep,
    registry: RegistryDep,
    person_id: str | None = None,
    format: ExportFormat = Query("zip", description="json | csv (ZIP of CSV files) | zip (JSON + CSV)"),
    include_documents: bool = Query(False, description="zip only: add the original files"),
) -> FileResponse:
    """Download the export as a file. ``person_id`` omitted = all persons (admins only)."""
    person = None
    if person_id is None:
        require_admin(user)
    else:
        person = require_person_access(session, user, person_id)
    settings = session_settings(session)
    settings.tmp_dir.mkdir(parents=True, exist_ok=True)
    _remove_stale_exports(settings.tmp_dir)
    name = export_filename(person, format)
    path = settings.tmp_dir / f"export-{new_id()}-{name}"
    write_export(
        session, registry, path, format, person_id=person_id, include_documents=include_documents, user_id=user.id
    )
    media = "application/json" if format == "json" else "application/zip"
    return FileResponse(
        path,
        media_type=media,
        headers={"Content-Disposition": content_disposition(name, False), "Cache-Control": "private, no-store"},
        background=BackgroundTask(lambda: path.unlink(missing_ok=True)),
    )
