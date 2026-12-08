"""File locations of the imaging module and upload sessions for chunked folder/ZIP uploads.

* originals:  ``library/<person-slug>/imaging/<study folder>/<series dir>/<instance file>.dcm`` (read-only)
* derived:    ``derived/<person_id>/imaging/<series_id>/thumb.png`` (re-creatable)
* uploads:    ``tmp/imaging-uploads/<upload_id>/{session.json, files/…}`` until the import job ran

The study folder is readable (plan.md §5), e.g. ``2025-11-12_mrt-schaedel-nativ_3f9a1c2b``: study date, modality,
region/description and a short hash of the StudyInstanceUID. It is fixed when the study is created; later imports
into the same study and user titles never move it. Imports before this scheme used the bare UID as folder name;
:mod:`app.modules.imaging.relocate` renames those once at startup.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
from dataclasses import dataclass
from datetime import date
from pathlib import Path, PurePosixPath
from typing import Any

from app.config import Settings
from app.db import new_id, utcnow
from app.text import slugify

UPLOAD_DIR = "imaging-uploads"
UPLOAD_ID_RE = re.compile(r"^[0-9a-f]{32}$")
UID_RE = re.compile(r"^[0-9.]{1,64}$")
MAX_REQUEST_BYTES = 32 * 1024 * 1024  # per upload request (below GA_MAX_BODY_MB, keeps memory low)
MAX_FILES_PER_SESSION = 100_000
MAX_SESSION_BYTES = 64 * 1024**3


def short_hash(value: str, length: int = 12) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:length]


def safe_uid(uid: str) -> str:
    """UIDs are digits and dots; anything else (broken files) is replaced by a hash."""
    return uid if UID_RE.match(uid) and ".." not in uid and not uid.startswith(".") else f"x{short_hash(uid, 24)}"


# DICOM modality -> German folder label (like the document kinds in library file names)
MODALITY_LABELS: dict[str, str] = {
    "MR": "mrt",
    "CT": "ct",
    "PT": "pet",
    "NM": "szintigrafie",
    "US": "ultraschall",
    "CR": "roentgen",
    "DX": "roentgen",
    "DR": "roentgen",
    "RG": "roentgen",
    "IO": "roentgen",
    "PX": "roentgen",
    "MG": "mammografie",
    "XA": "angiografie",
    "RF": "durchleuchtung",
    "OPT": "oct",
    "ES": "endoskopie",
}
FALLBACK_LABEL = "bildgebung"  # presentation states, documents, unknown modalities
NO_DATE = "ohne-datum"
# words that only repeat the modality in the description ("MRT Schädel" -> "mrt-schaedel", not "mrt-mrt-schaedel")
_LABEL_ALIASES: dict[str, frozenset[str]] = {
    "mrt": frozenset({"mr", "mri", "kernspin"}),
    "roentgen": frozenset({"rontgen", "xray"}),
    "ultraschall": frozenset({"us", "sono", "sonografie", "sonographie"}),
}
REGION_MAX = 40


def study_folder_name(
    study_uid: str, study_date: date | None, modality: str | None, text: str | None, *, hash_length: int = 8
) -> str:
    """``2025-11-12_mrt-schaedel-nativ_3f9a1c2b``: date, modality label, region from ``text`` (study description
    or body part) and a short hash of the StudyInstanceUID, so names stay unique and stable per study."""
    code = (modality or "").strip().upper()
    label = MODALITY_LABELS.get(code, FALLBACK_LABEL)
    drop = {label, code.lower(), *_LABEL_ALIASES.get(label, ())}
    words = [w for w in slugify(text or "", 120, "").split("-") if w and w not in drop]
    region = "-".join(words)[:REGION_MAX].strip("-")
    head = f"{study_date.isoformat() if study_date else NO_DATE}_{label}"
    return f"{head}{'-' + region if region else ''}_{short_hash(study_uid, hash_length)}"


def legacy_study_folder(study_uid: str) -> str:
    """Folder name of imports before readable names (the bare StudyInstanceUID)."""
    return safe_uid(study_uid)


def study_relpath(person_slug: str, folder: str) -> str:
    return f"library/{person_slug}/imaging/{folder}"


def instance_relpath(
    study_path: str, series_uid: str, series_number: int | None, sop_uid: str, number: int | None
) -> str:
    """Path below the study's ``storage_path``; short names keep Windows paths well under 260 characters."""
    series_dir = f"S{series_number if series_number is not None else 0:04d}_{short_hash(series_uid, 8)}"
    name = f"{number if number is not None else 0:05d}_{short_hash(sop_uid, 16)}.dcm"
    return f"{study_path}/{series_dir}/{name}"


def derived_series_dir(settings: Settings, person_id: str, series_id: str) -> Path:
    return settings.derived_dir / person_id / "imaging" / series_id


def make_read_only(path: Path) -> None:
    path.chmod(stat.S_IREAD | stat.S_IRGRP)


def remove_tree(path: Path) -> None:
    """Delete a directory tree including read-only originals (explicit user action only)."""

    def _writable(func: Any, target: str, _exc: Any) -> None:
        os.chmod(target, stat.S_IWRITE | stat.S_IREAD)
        func(target)

    if path.is_dir():
        shutil.rmtree(path, onexc=_writable)


# --- upload sessions -------------------------------------------------------------------------------
class UploadError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def clean_relpath(raw: str) -> PurePosixPath:
    """Relative path from the browser (``webkitRelativePath``) -> safe POSIX path, or ``UploadError``."""
    value = (raw or "").replace("\\", "/").strip()
    parts = [p for p in value.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts) or ":" in parts[0] or len(parts) > 32:
        raise UploadError("invalid_path", "Invalid relative path")
    cleaned = []
    for part in parts:
        part = re.sub(r"[\x00-\x1f<>:\"|?*]", "_", part).rstrip(". ") or "_"
        cleaned.append(part[:120])
    return PurePosixPath(*cleaned)


@dataclass
class UploadSession:
    id: str
    root: Path
    person_id: str
    user_id: str

    @property
    def files_dir(self) -> Path:
        return self.root / "files"

    def stats(self) -> tuple[int, int]:
        count = size = 0
        if self.files_dir.is_dir():
            for path in self.files_dir.rglob("*"):
                if path.is_file():
                    count += 1
                    size += path.stat().st_size
        return count, size

    def target(self, relpath: str) -> Path:
        dest = self.files_dir.joinpath(*clean_relpath(relpath).parts)
        if not dest.resolve().is_relative_to(self.files_dir.resolve()):
            raise UploadError("invalid_path", "Invalid relative path")
        return dest


def uploads_root(settings: Settings) -> Path:
    return settings.tmp_dir / UPLOAD_DIR


def create_session(settings: Settings, person_id: str, user_id: str) -> UploadSession:
    upload_id = new_id()
    root = uploads_root(settings) / upload_id
    (root / "files").mkdir(parents=True, exist_ok=True)
    meta = {"person_id": person_id, "user_id": user_id, "created_at": utcnow().isoformat()}
    (root / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    return UploadSession(upload_id, root, person_id, user_id)


def load_session(settings: Settings, upload_id: str) -> UploadSession | None:
    if not UPLOAD_ID_RE.match(upload_id):
        return None
    root = uploads_root(settings) / upload_id
    try:
        meta = json.loads((root / "session.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return UploadSession(upload_id, root, str(meta.get("person_id", "")), str(meta.get("user_id", "")))


def drop_session(session: UploadSession) -> None:
    remove_tree(session.root)


def mark_committed(session: UploadSession) -> None:
    """The import job owns the session now; the stale sweep keeps it much longer."""
    (session.root / "committed").touch()


def drop_stale_sessions(settings: Settings, max_age_hours: float = 48, committed_hours: float = 24 * 14) -> int:
    """Remove upload sessions that were never committed (startup hook). Returns the number removed."""
    root = uploads_root(settings)
    if not root.is_dir():
        return 0
    now = utcnow().timestamp()
    removed = 0
    for path in root.iterdir():
        meta = path / "session.json"
        try:
            stamp = meta.stat().st_mtime if meta.exists() else path.stat().st_mtime
        except OSError:
            continue
        limit = committed_hours if (path / "committed").exists() else max_age_hours
        if path.is_dir() and stamp < now - limit * 3600:
            remove_tree(path)
            removed += 1
    return removed
