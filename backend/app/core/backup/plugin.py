"""Backup plugin: admin API (``/api/v1/backup``), jobs and the CLI commands ``app backup`` / ``app restore``."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import APIRouter, status
from fastapi.responses import FileResponse
from pydantic import Field
from sqlalchemy import select

from app.core.auth import AdminUser
from app.core.backup import service
from app.core.documents.files import content_disposition
from app.core.jobs.contract import JobContext, PermanentJobError
from app.core.jobs.models import Job
from app.core.jobs.service import enqueue
from app.core.reminders.scheduling import (
    cancel_scheduled,
    ensure_scheduled,
    next_local_time,
    next_run,
    prune_finished,
    schedule_next,
)
from app.core.settings.service import get_setting, set_setting
from app.db import SessionDep, utcnow
from app.deps import SettingsDep
from app.errors import ApiError, not_found
from app.plugins import CliCommand, CliContext, Plugin, StartupContext
from app.schemas import ApiModel

CREATE_JOB = "backup.create"
AUTO_JOB = "backup.auto"
router = APIRouter()


class BackupInfo(ApiModel):
    name: str
    size: int
    modified_at: datetime


class AutoBackup(ApiModel):
    enabled: bool = False
    hour: int = Field(default=2, ge=0, le=23)
    keep: int = Field(default=7, ge=1, le=100)


class BackupJob(ApiModel):
    id: str
    status: str
    error: str | None
    result: dict[str, Any] | None
    created_at: datetime


class BackupOverview(ApiModel):
    backups: list[BackupInfo]
    folder: str
    auto: AutoBackup
    next_auto: datetime | None
    last_job: BackupJob | None


class BackupStarted(ApiModel):
    job_id: str


class BackupVerified(ApiModel):
    ok: bool
    files: int
    created_at: str | None
    app_version: str | None


def _auto(session) -> AutoBackup:
    raw = get_setting(session, "backup.auto", default=None)
    try:
        return AutoBackup.model_validate(raw) if isinstance(raw, dict) else AutoBackup()
    except ValueError:
        return AutoBackup()


def _overview(session, settings) -> BackupOverview:
    job = session.scalar(
        select(Job).where(Job.type.in_((CREATE_JOB, AUTO_JOB)), Job.status != "queued").order_by(Job.created_at.desc())
    )
    running = session.scalar(select(Job).where(Job.type == CREATE_JOB, Job.status.in_(("queued", "running"))))
    last = running or job
    return BackupOverview(
        backups=[BackupInfo(**b) for b in service.list_backups(settings)],
        folder=str(settings.backups_dir),
        auto=_auto(session),
        next_auto=next_run(session, AUTO_JOB),
        last_job=BackupJob.model_validate(last) if last is not None else None,
    )


@router.get("", response_model=BackupOverview)
def backup_overview(_admin: AdminUser, session: SessionDep, settings: SettingsDep) -> BackupOverview:
    """Backups in ``DATA_DIR/backups``, automatic backup settings and the last backup job (admin)."""
    return _overview(session, settings)


@router.post("", response_model=BackupStarted, status_code=status.HTTP_202_ACCEPTED)
def start_backup(_admin: AdminUser, session: SessionDep) -> BackupStarted:
    """Create a backup in the background (job ``backup.create``); poll ``GET /api/v1/backup``."""
    job = enqueue(session, CREATE_JOB, {}, target=("system", CREATE_JOB), dedupe=True, max_attempts=1)
    session.commit()
    return BackupStarted(job_id=job.id)


@router.put("/auto", response_model=BackupOverview)
def update_auto(body: AutoBackup, _admin: AdminUser, session: SessionDep, settings: SettingsDep) -> BackupOverview:
    set_setting(session, "backup.auto", body.model_dump())
    if body.enabled:
        job = ensure_scheduled(session, AUTO_JOB, next_local_time(body.hour))
        job.run_after = next_local_time(body.hour)
    else:
        cancel_scheduled(session, AUTO_JOB)
    session.commit()
    return _overview(session, settings)


def _file(settings, name: str) -> Path:
    try:
        path = service.backup_path(settings, name)
    except service.BackupError as exc:
        raise not_found("backup") from exc
    if not path.is_file():
        raise not_found("backup")
    return path


@router.get("/{name}", response_class=FileResponse)
def download_backup(name: str, _admin: AdminUser, settings: SettingsDep) -> FileResponse:
    path = _file(settings, name)
    return FileResponse(
        path,
        media_type="application/zip",
        headers={"Content-Disposition": content_disposition(name, False), "Cache-Control": "private, no-store"},
    )


@router.post("/{name}/verify", response_model=BackupVerified)
def verify(name: str, _admin: AdminUser, settings: SettingsDep) -> BackupVerified:
    """Check every checksum of a stored backup."""
    try:
        manifest = service.verify_backup(_file(settings, name))
    except service.BackupError as exc:
        raise ApiError(422, "backup_invalid", str(exc)) from exc
    return BackupVerified(
        ok=True,
        files=len(manifest["files"]),
        created_at=manifest.get("created_at"),
        app_version=manifest.get("app_version"),
    )


@router.delete("/{name}", status_code=status.HTTP_204_NO_CONTENT)
def delete_backup(name: str, _admin: AdminUser, settings: SettingsDep) -> None:
    _file(settings, name).unlink()


# --- jobs ------------------------------------------------------------------------------------------
def _result(result: service.BackupResult) -> dict[str, Any]:
    return {"name": result.path.name, "size": result.size, "files": result.files}


def create_job(ctx: JobContext) -> dict[str, Any] | None:
    try:
        return _result(service.create_backup(ctx.settings))
    except service.BackupError as exc:
        raise PermanentJobError(str(exc)) from exc


def auto_job(ctx: JobContext) -> dict[str, Any] | None:
    session = ctx.session
    auto = _auto(session)
    if not auto.enabled:
        return {"skipped": "disabled"}
    try:
        result = service.create_backup(ctx.settings)
        service.prune_backups(ctx.settings, auto.keep)
        return _result(result)
    except service.BackupError as exc:
        raise PermanentJobError(str(exc)) from exc
    finally:
        schedule_next(session, AUTO_JOB, next_local_time(auto.hour, now=utcnow() + timedelta(minutes=1)))
        prune_finished(session, AUTO_JOB, timedelta(days=30))
        session.commit()


def _startup(ctx: StartupContext) -> None:
    if not ctx.settings.worker_enabled:  # periodic jobs need the worker thread
        return
    with ctx.db.session() as session:
        auto = _auto(session)
        if auto.enabled:
            ensure_scheduled(session, AUTO_JOB, next_local_time(auto.hour))
            session.commit()


# --- CLI -------------------------------------------------------------------------------------------
def _configure_backup(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--out", type=Path, default=None, help="Zieldatei (.zip) oder Ordner; Standard DATA_DIR/backups"
    )


def _run_backup(args: argparse.Namespace, ctx: CliContext) -> int:
    try:
        result = service.create_backup(ctx.settings, args.out)
    except service.BackupError as exc:
        print(f"Sicherung fehlgeschlagen: {exc}", file=sys.stderr)
        return 1
    print(f"Sicherung geschrieben: {result.path} ({result.files} Dateien, {result.size} Bytes)")
    return 0


def _configure_restore(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("path", type=Path, help="Sicherungsdatei (.zip)")
    parser.add_argument("--data-dir", type=Path, default=None, help="Leerer Ziel-Datenordner (Standard: GA_DATA_DIR)")
    parser.add_argument("--verify-only", action="store_true", help="Nur prüfen, nichts wiederherstellen")


def _run_restore(args: argparse.Namespace, ctx: CliContext) -> int:
    try:
        if args.verify_only:
            manifest = service.verify_backup(args.path)
            print(f"Sicherung in Ordnung: {len(manifest['files'])} Dateien, erstellt {manifest.get('created_at')}")
            return 0
        target = args.data_dir or ctx.settings.data_dir
        from app.config import ensure_outside_repo

        result = service.restore_backup(args.path, ensure_outside_repo(target))
    except (service.BackupError, ValueError) as exc:
        print(f"Wiederherstellung abgebrochen: {exc}", file=sys.stderr)
        return 1
    print(f"Wiederhergestellt nach {result.target}: {result.files} Dateien geprüft (Sicherung vom {result.created_at})")
    print("Hinweis: Anmeldungen sind nach der Wiederherstellung neu nötig.")
    return 0


plugin = Plugin(
    name="backup",
    router=router,
    job_handlers={CREATE_JOB: create_job, AUTO_JOB: auto_job},
    cli_commands=[
        CliCommand(
            name="backup",
            help="Konsistente Sicherung (Datenbank + library/ + derived/) mit Prüfsummen",
            configure=_configure_backup,
            run=_run_backup,
        ),
        CliCommand(
            name="restore",
            help="Sicherung in einen leeren Datenordner wiederherstellen (mit Prüfung)",
            configure=_configure_restore,
            run=_run_restore,
        ),
    ],
    startup=_startup,
    description="Backups: SQLite snapshot + files with manifest/sha256, verified restore, automatic backups",
)
