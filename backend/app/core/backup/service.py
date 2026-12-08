"""Consistent backups and verified restore (plan.md §5, docs/backup.md).

``create_backup(settings, out)``  ZIP with a snapshot of ``app.db`` (sqlite3 backup API, safe while the app
                                  runs), ``library/`` and ``derived/`` plus ``manifest.json`` (SHA-256 of every file)
``verify_backup(path)``           check structure, paths and every checksum without extracting anything permanent
``restore_backup(path, target)``  restore into an **empty** data directory; verifies before moving into place

``secret.key`` is not part of a backup (only login sessions depend on it - users log in again after a
restore); API tokens are stored hashed in the database and keep working. ``inbox/``, ``tmp/`` and
``backups/`` are not included either.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import stat
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any

from app import __version__
from app.config import Settings
from app.db import new_id, utcnow

log = logging.getLogger(__name__)

FORMAT_ID = "gesundheitsakte-backup"
FORMAT_VERSION = 1
DB_NAME = "app.db"
INCLUDED_DIRS = ("library", "derived")
NAME_RE = re.compile(r"^gesundheitsakte-backup-[0-9]{8}-[0-9]{6}(-[a-z0-9]+)?\.zip$")
STORED_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".dcm", ".zip", ".gz"}
CHUNK = 1024 * 1024


class BackupError(Exception):
    """Backup or restore refused/failed. The message is safe to show (no data)."""


@dataclass
class BackupResult:
    path: Path
    size: int
    files: int
    created_at: datetime
    database_bytes: int = 0
    manifest: dict[str, Any] = field(default_factory=dict)


@dataclass
class RestoreResult:
    target: Path
    files: int
    database_bytes: int
    created_at: str | None
    app_version: str | None


def backup_filename(now: datetime | None = None) -> str:
    return f"gesundheitsakte-backup-{(now or utcnow()).strftime('%Y%m%d-%H%M%S')}.zip"


def _sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            hasher.update(chunk)
    return hasher.hexdigest()


def snapshot_database(db_path: Path, dest: Path) -> int:
    """Consistent copy of a live SQLite database (WAL-safe) via the sqlite3 backup API."""
    if not db_path.is_file():
        raise BackupError("no database found in the data directory")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.unlink(missing_ok=True)
    source = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=30)
    try:
        target = sqlite3.connect(dest)
        try:
            source.backup(target)
            target.execute("PRAGMA journal_mode=DELETE")
            result = target.execute("PRAGMA integrity_check").fetchone()
            if not result or result[0] != "ok":
                raise BackupError("database snapshot failed the integrity check")
        finally:
            target.close()
    finally:
        source.close()
    return dest.stat().st_size


def _resolve_out(settings: Settings, out: Path | None, now: datetime) -> Path:
    if out is None:
        folder = settings.backups_dir
    else:
        out = out.expanduser()
        if not (out.is_dir() or (not out.suffix and not out.exists())):
            return out
        folder = out
    target = folder / backup_filename(now)
    if target.exists():  # two backups within the same second
        target = target.with_name(target.stem + f"-{new_id()[:6]}.zip")
    return target


def create_backup(settings: Settings, out: Path | None = None) -> BackupResult:
    """Write a backup ZIP. ``out`` = file or directory (default ``DATA_DIR/backups``)."""
    now = utcnow()
    target = _resolve_out(settings, out, now).resolve()
    for name in INCLUDED_DIRS:
        if target.is_relative_to((settings.data_dir / name).resolve()):
            raise BackupError(f"the backup must not be written into {name}/")
    target.parent.mkdir(parents=True, exist_ok=True)
    settings.tmp_dir.mkdir(parents=True, exist_ok=True)
    snapshot = settings.tmp_dir / f"backup-{new_id()}.db"
    partial = target.with_name(target.name + ".partial")
    files: list[dict[str, Any]] = []
    try:
        db_bytes = snapshot_database(settings.db_path, snapshot)
        with zipfile.ZipFile(partial, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
            archive.write(snapshot, DB_NAME)
            files.append({"path": DB_NAME, "size": db_bytes, "sha256": _sha256(snapshot)})
            for name in INCLUDED_DIRS:
                root = settings.data_dir / name
                if not root.is_dir():
                    continue
                for path in sorted(root.rglob("*")):
                    if not path.is_file() or path.name.endswith((".tmp", ".partial")):
                        continue
                    arcname = path.relative_to(settings.data_dir).as_posix()
                    compress = zipfile.ZIP_STORED if path.suffix.lower() in STORED_SUFFIXES else zipfile.ZIP_DEFLATED
                    digest = _sha256(path)
                    archive.write(path, arcname, compress_type=compress)
                    files.append({"path": arcname, "size": path.stat().st_size, "sha256": digest})
            manifest = {
                "format": FORMAT_ID,
                "version": FORMAT_VERSION,
                "app_version": __version__,
                "created_at": now.isoformat(),
                "database": DB_NAME,
                "counts": {name: sum(1 for f in files if f["path"].startswith(f"{name}/")) for name in INCLUDED_DIRS},
                "files": files,
            }
            archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        os.replace(partial, target)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    finally:
        snapshot.unlink(missing_ok=True)
    log.info("Backup written (%d files, %d bytes)", len(files), target.stat().st_size)
    return BackupResult(
        path=target,
        size=target.stat().st_size,
        files=len(files),
        created_at=now,
        database_bytes=db_bytes,
        manifest=manifest,
    )


# --- verification / restore ------------------------------------------------------------------------
def _safe_member(name: str) -> bool:
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or ":" in name or "\\" in name or not path.parts:
        return False
    return path.as_posix() == DB_NAME or path.parts[0] in INCLUDED_DIRS


def read_manifest(archive: zipfile.ZipFile) -> dict[str, Any]:
    try:
        manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
    except KeyError as exc:
        raise BackupError("manifest.json is missing - not a Gesundheitsakte backup") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BackupError("manifest.json is unreadable") from exc
    if manifest.get("format") != FORMAT_ID:
        raise BackupError("not a Gesundheitsakte backup")
    if int(manifest.get("version", 0)) > FORMAT_VERSION:
        raise BackupError("backup format is newer than this app version")
    files = manifest.get("files")
    if not isinstance(files, list) or not any(f.get("path") == DB_NAME for f in files if isinstance(f, dict)):
        raise BackupError("the backup contains no database")
    return manifest


def _check_entries(archive: zipfile.ZipFile, manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:
    expected: dict[str, dict[str, Any]] = {}
    for entry in manifest["files"]:
        name = str(entry.get("path", ""))
        if not _safe_member(name) or name in expected:
            raise BackupError("the backup contains an invalid path")
        expected[name] = entry
    members = {info.filename for info in archive.infolist() if not info.is_dir()} - {"manifest.json"}
    if members != set(expected):
        raise BackupError("the backup content does not match its manifest")
    return expected


def _copy_member(archive: zipfile.ZipFile, name: str, dest: Path) -> str:
    hasher = hashlib.sha256()
    dest.parent.mkdir(parents=True, exist_ok=True)
    with archive.open(name) as source, dest.open("wb") as out:
        while chunk := source.read(CHUNK):
            hasher.update(chunk)
            out.write(chunk)
    return hasher.hexdigest()


def verify_backup(path: Path) -> dict[str, Any]:
    """Validate structure and every SHA-256 (streams each member once). Returns the manifest."""
    if not zipfile.is_zipfile(path):
        raise BackupError("not a ZIP file")
    with zipfile.ZipFile(path) as archive:
        manifest = read_manifest(archive)
        expected = _check_entries(archive, manifest)
        for name, entry in expected.items():
            hasher = hashlib.sha256()
            with archive.open(name) as source:
                while chunk := source.read(CHUNK):
                    hasher.update(chunk)
            if hasher.hexdigest() != entry.get("sha256"):
                raise BackupError("checksum mismatch - the backup is damaged")
    return manifest


def _is_empty_dir(path: Path) -> bool:
    if not path.exists():
        return True
    if not path.is_dir():
        return False
    return all(child.is_dir() and _is_empty_dir(child) for child in path.iterdir())


def _make_read_only(path: Path) -> None:
    path.chmod(stat.S_IREAD | stat.S_IRGRP)


def restore_backup(archive_path: Path, target: Path) -> RestoreResult:
    """Restore into ``target`` (must be empty or contain only empty folders). Nothing is overwritten."""
    target = target.expanduser().resolve()
    if not _is_empty_dir(target):
        raise BackupError("the target data directory is not empty - restore only into an empty directory")
    if not zipfile.is_zipfile(archive_path):
        raise BackupError("not a ZIP file")
    target.mkdir(parents=True, exist_ok=True)
    staging = target / f".restore-{new_id()[:8]}"
    try:
        with zipfile.ZipFile(archive_path) as archive:
            manifest = read_manifest(archive)
            expected = _check_entries(archive, manifest)
            for name, entry in expected.items():
                digest = _copy_member(archive, name, staging / name)
                if digest != entry.get("sha256"):
                    raise BackupError("checksum mismatch - the backup is damaged")
        connection = sqlite3.connect(staging / DB_NAME)
        try:
            result = connection.execute("PRAGMA integrity_check").fetchone()
        finally:
            connection.close()
        if not result or result[0] != "ok":
            raise BackupError("the restored database failed the integrity check")
        for child in staging.iterdir():
            destination = target / child.name
            if destination.exists():
                if destination.is_dir() and _is_empty_dir(destination):
                    shutil.rmtree(destination)
                else:
                    raise BackupError("the target data directory changed during the restore")
            os.replace(child, destination)
        library = target / "library"
        if library.is_dir():
            for path in library.rglob("*"):
                if path.is_file():
                    _make_read_only(path)
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
    log.info("Backup restored (%d files)", len(expected))
    return RestoreResult(
        target=target,
        files=len(expected),
        database_bytes=(target / DB_NAME).stat().st_size,
        created_at=manifest.get("created_at"),
        app_version=manifest.get("app_version"),
    )


def list_backups(settings: Settings) -> list[dict[str, Any]]:
    folder = settings.backups_dir
    if not folder.is_dir():
        return []
    out = []
    for path in sorted(folder.glob("gesundheitsakte-backup-*.zip"), reverse=True):
        if NAME_RE.match(path.name):
            info = path.stat()
            out.append(
                {
                    "name": path.name,
                    "size": info.st_size,
                    "modified_at": datetime.fromtimestamp(info.st_mtime).astimezone(),
                }
            )
    return out


def backup_path(settings: Settings, name: str) -> Path:
    if not NAME_RE.match(name):
        raise BackupError("invalid backup name")
    return settings.backups_dir / name


def prune_backups(settings: Settings, keep: int) -> int:
    """Keep the newest ``keep`` backups in ``DATA_DIR/backups`` (automatic backups only use this)."""
    removed = 0
    for entry in list_backups(settings)[max(keep, 1) :]:
        (settings.backups_dir / entry["name"]).unlink(missing_ok=True)
        removed += 1
    return removed
