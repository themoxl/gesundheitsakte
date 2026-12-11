"""Watch folder: ``DATA_DIR/inbox/<person-slug>/`` is polled in the background (plan.md §5, §7).

* Every file in a person folder (also in sub folders) is imported with :func:`store_document`.
* Only **after** the copy in ``library/`` has been verified (SHA-256 of copy == SHA-256 of the source) and the
  database row is committed, the source is moved to ``inbox/.done/<YYYY-MM-DD>/``. Nothing is ever deleted.
* Unknown slug or files directly in ``inbox/`` -> ``inbox/.unassigned/`` (folder name kept).
* Unsupported file types -> ``inbox/.failed/<YYYY-MM-DD>/``.
* Files still being written (modified within ``SETTLE_SECONDS``) are left for the next run.

Switch on under Einstellungen › Dokumente (global settings ``documents.inbox_*``). Runs as the periodic job
``documents.inbox_scan`` in the worker thread; a scan can also be started by hand. Logs contain counts only,
never file names (they may contain names or diagnoses).
"""

from __future__ import annotations

import hashlib
import logging
import shutil
import threading
from dataclasses import asdict, dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.documents.contract import DOCUMENT_KINDS, KIND_AUTO
from app.core.documents.files import remove_file
from app.core.documents.service import UnsupportedDocument, store_document
from app.core.jobs.contract import JobContext
from app.core.persons.models import Person
from app.core.reminders.scheduling import (
    cancel_scheduled,
    ensure_scheduled,
    local_today,
    next_run,
    prune_finished,
    schedule_next,
)
from app.core.settings.service import get_setting, set_setting
from app.db import session_settings, utcnow

log = logging.getLogger(__name__)

INBOX_JOB = "documents.inbox_scan"
SETTLE_SECONDS = 5.0
MIN_INTERVAL, MAX_INTERVAL = 15, 86_400
DONE, UNASSIGNED, FAILED = ".done", ".unassigned", ".failed"
IGNORED_NAMES = {"desktop.ini", "thumbs.db", ".ds_store"}
IGNORED_SUFFIXES = (".tmp", ".part", ".crdownload", ".partial", ".download")

_LOCK = threading.Lock()


@dataclass
class InboxSettings:
    enabled: bool = False
    interval: int = 60
    kind: str = "other"


@dataclass
class InboxResult:
    imported: int = 0
    duplicates: int = 0
    unassigned: int = 0
    failed: int = 0
    waiting: int = 0
    busy: bool = False
    document_ids: list[str] = field(default_factory=list)


def inbox_dir(session: Session) -> Path:
    return session_settings(session).data_dir / "inbox"


def load_settings(session: Session) -> InboxSettings:
    interval = get_setting(session, "documents.inbox_interval", default=60)
    kind = get_setting(session, "documents.inbox_kind", default="other")
    return InboxSettings(
        enabled=get_setting(session, "documents.inbox_enabled", default=False) is True,
        interval=int(interval) if isinstance(interval, int) else 60,
        kind=kind if kind in DOCUMENT_KINDS or kind == KIND_AUTO else "other",
    )


def save_settings(session: Session, *, enabled: bool | None, interval: int | None, kind: str | None) -> InboxSettings:
    """Store the global settings and (un)schedule the polling job. Caller commits."""
    if interval is not None:
        set_setting(session, "documents.inbox_interval", max(MIN_INTERVAL, min(int(interval), MAX_INTERVAL)))
    if kind is not None:
        if kind not in DOCUMENT_KINDS and kind != KIND_AUTO:
            raise ValueError("unknown document kind")
        set_setting(session, "documents.inbox_kind", kind)
    if enabled is not None:
        set_setting(session, "documents.inbox_enabled", bool(enabled))
    session.flush()
    current = load_settings(session)
    if current.enabled:
        ensure_layout(session)
        ensure_scheduled(session, INBOX_JOB, utcnow() + timedelta(seconds=5), move_earlier=True)
    else:
        cancel_scheduled(session, INBOX_JOB)
    return current


def ensure_layout(session: Session) -> Path:
    """Create ``inbox/`` with one folder per person and the ``.done/.unassigned/.failed`` folders."""
    root = inbox_dir(session)
    for name in (DONE, UNASSIGNED, FAILED):
        (root / name).mkdir(parents=True, exist_ok=True)
    for slug in session.scalars(select(Person.slug)):
        (root / slug).mkdir(exist_ok=True)
    return root


def _ignored(path: Path) -> bool:
    name = path.name.lower()
    return name.startswith((".", "~$")) or name in IGNORED_NAMES or name.endswith(IGNORED_SUFFIXES)


def _files(folder: Path) -> list[Path]:
    out: list[Path] = []
    for path in sorted(folder.rglob("*")):
        if any(part.startswith(".") for part in path.relative_to(folder).parts[:-1]):
            continue
        if path.is_file() and not _ignored(path):
            out.append(path)
    return out


def _settled(path: Path, settle_seconds: float) -> bool:
    try:
        return utcnow().timestamp() - path.stat().st_mtime >= settle_seconds
    except OSError:
        return False


def _sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            hasher.update(chunk)
    return hasher.hexdigest()


def _unique_target(folder: Path, name: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / name
    stem, suffix, counter = target.stem, target.suffix, 1
    while target.exists():
        target = folder / f"{stem} ({counter}){suffix}"
        counter += 1
    return target


def _move(path: Path, folder: Path) -> bool:
    try:
        shutil.move(str(path), str(_unique_target(folder, path.name)))
        return True
    except OSError:  # e.g. still opened by the scanner software on Windows -> next run
        return False


def _import(session: Session, person: Person, path: Path, kind: str, root: Path, result: InboxResult) -> None:
    settings = session_settings(session)
    try:
        stored = store_document(session, person, path, filename=path.name, kind=kind)
    except UnsupportedDocument:
        session.rollback()
        if _move(path, root / FAILED / local_today().isoformat()):
            result.failed += 1
        return
    document = stored.document
    copy = settings.data_dir / document.file_path
    verified = copy.is_file() and _sha256(copy) == document.sha256 and _sha256(path) == document.sha256
    if not verified:  # source changed while reading or the copy is broken: keep the source, undo the import
        if not stored.duplicate:
            session.rollback()
            remove_file(copy)
        else:
            session.rollback()
        result.waiting += 1
        return
    session.commit()  # the row is durable before the source leaves the inbox
    if _move(path, root / DONE / local_today().isoformat()):
        if stored.duplicate:
            result.duplicates += 1
        else:
            result.imported += 1
            result.document_ids.append(document.id)
    else:
        result.waiting += 1


def scan_inbox(session: Session, *, settle_seconds: float = SETTLE_SECONDS, kind: str | None = None) -> InboxResult:
    """Import everything that is ready. Commits per file. Thread-safe (a parallel scan returns ``busy``)."""
    if not _LOCK.acquire(blocking=False):
        return InboxResult(busy=True)
    try:
        root = ensure_layout(session)
        session.commit()
        kind = kind or load_settings(session).kind
        persons = {p.slug: p for p in session.scalars(select(Person))}
        result = InboxResult()
        for entry in sorted(root.iterdir()):
            if entry.name.startswith("."):
                continue
            if entry.is_file():
                if not _ignored(entry) and _settled(entry, settle_seconds) and _move(entry, root / UNASSIGNED):
                    result.unassigned += 1
                continue
            person = persons.get(entry.name)
            for path in _files(entry):
                if not _settled(path, settle_seconds):
                    result.waiting += 1
                    continue
                if person is None:
                    target = root / UNASSIGNED / entry.name / path.relative_to(entry).parent
                    if _move(path, target):
                        result.unassigned += 1
                    continue
                _import(session, person, path, kind, root, result)
        _remember(session, result)
        session.commit()
        if result.imported or result.duplicates or result.unassigned or result.failed:
            log.info(
                "Inbox scan: %d imported, %d duplicates, %d unassigned, %d failed",
                result.imported,
                result.duplicates,
                result.unassigned,
                result.failed,
            )
        return result
    finally:
        _LOCK.release()


def _remember(session: Session, result: InboxResult) -> None:
    data = {k: v for k, v in asdict(result).items() if k not in ("document_ids", "busy")}
    set_setting(session, "documents.inbox_last_run", {"at": utcnow().isoformat(), **data})


def _count(folder: Path) -> int:
    if not folder.is_dir():
        return 0
    return sum(1 for p in folder.rglob("*") if p.is_file() and not _ignored(p))


def inbox_status(session: Session) -> dict[str, Any]:
    root = inbox_dir(session)
    current = load_settings(session)
    persons = list(session.execute(select(Person.id, Person.slug, Person.display_name).order_by(Person.sort_order)))
    pending = []
    for person_id, slug, name in persons:
        pending.append({"person_id": person_id, "slug": slug, "name": name, "files": _count(root / slug)})
    known = {slug for _, slug, _ in persons}
    unknown = 0
    if root.is_dir():
        for entry in root.iterdir():
            if entry.name.startswith("."):
                continue
            if entry.is_file() and not _ignored(entry):
                unknown += 1
            elif entry.is_dir() and entry.name not in known:
                unknown += _count(entry)
    last = get_setting(session, "documents.inbox_last_run", default=None)
    return {
        "enabled": current.enabled,
        "interval": current.interval,
        "kind": current.kind,
        "path": str(root),
        "folders": pending,
        "unknown_files": unknown,
        "unassigned_files": _count(root / UNASSIGNED),
        "failed_files": _count(root / FAILED),
        "last_run": last if isinstance(last, dict) else None,
        "next_run": next_run(session, INBOX_JOB),
    }


def inbox_job(ctx: JobContext) -> dict[str, Any] | None:
    session = ctx.session
    current = load_settings(session)
    if not current.enabled:
        return {"skipped": "disabled"}
    try:
        result = scan_inbox(session)
    finally:
        session.rollback()  # discard a half-finished file import; committed imports stay
        if load_settings(session).enabled:
            schedule_next(session, INBOX_JOB, utcnow() + timedelta(seconds=current.interval))
        prune_finished(session, INBOX_JOB, timedelta(hours=6))
    return {k: v for k, v in asdict(result).items() if k != "document_ids"}


def schedule_on_startup(session: Session) -> None:
    if load_settings(session).enabled:
        ensure_scheduled(session, INBOX_JOB, utcnow() + timedelta(seconds=30), move_earlier=True)
        session.commit()
