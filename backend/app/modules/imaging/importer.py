"""DICOM import ("eigenständiger Import", plan.md §2): CD/DICOMDIR, folders, ZIP archives, single files.

Every image object is copied unchanged (read-only) below the study folder
``library/<person-slug>/imaging/<date>_<modality>-<region>_<id>/`` (named when the study is created, see
:mod:`app.modules.imaging.storage`) and indexed in ``imaging_study`` / ``imaging_series`` / ``imaging_instance``.
Later imports into an existing study use its stored ``storage_path``. Duplicates (same SOPInstanceUID for
the same person) are skipped, so re-importing a CD is harmless - and adds objects an older version skipped
(color images were skipped before they were supported). Color objects (RGB, YBR_*, PALETTE COLOR: 3D renderings,
screenshots, ultrasound) are stored and indexed like grayscale ones and flagged ``color``. Presentation states (PR)
are kept as well; their softcopy windows become the default window of the referenced images (as in DICOM-Viewer).

Entry points: :class:`ImportRun` (used by the job handler ``imaging.import``, the CLI ``app import-dicom`` and
the demo seed) and :func:`import_job`.
"""

from __future__ import annotations

import hashlib
import logging
import shutil
import zipfile
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pydicom
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.jobs.contract import JobContext, PermanentJobError
from app.core.jobs.models import Job
from app.core.persons.models import Person
from app.db import new_id
from app.modules.imaging import dicom, render
from app.modules.imaging.models import ImagingInstance, ImagingSeries, ImagingStudy
from app.modules.imaging.storage import (
    clean_relpath,
    drop_session,
    instance_relpath,
    legacy_study_folder,
    load_session,
    make_read_only,
    study_folder_name,
    study_relpath,
)

log = logging.getLogger(__name__)

IMPORT_JOB = "imaging.import"
CHUNK = 1024 * 1024
ZIP_MAX_TOTAL = 32 * 1024**3
ZIP_MAX_ENTRY = 4 * 1024**3
ZIP_MAX_RATIO = 400  # uncompressed/compressed above this (and > 64 MB) looks like a zip bomb
ZIP_MAX_ENTRIES = 200_000

ProgressFn = Callable[["ImportStats", str], None]


class ImportInputError(ValueError):
    """Input is unusable as a whole (broken ZIP, zip bomb, missing path). Message has no values."""


@dataclass
class ImportStats:
    total: int = 0
    processed: int = 0
    new_instances: int = 0
    duplicates: int = 0
    skipped: int = 0
    errors: int = 0
    presentation_states: int = 0
    study_ids: list[str] = field(default_factory=list)
    skip_reasons: Counter[str] = field(default_factory=Counter)

    def as_dict(self, phase: str) -> dict[str, Any]:
        return {
            "phase": phase,
            "total": self.total,
            "processed": self.processed,
            "new_instances": self.new_instances,
            "duplicates": self.duplicates,
            "skipped": self.skipped,
            "errors": self.errors,
            "presentation_states": self.presentation_states,
            "study_ids": list(self.study_ids),
            "skip_reasons": dict(self.skip_reasons),
        }


# --- discovery ------------------------------------------------------------------------------------
def _case_insensitive(base: Path, parts: list[str]) -> Path | None:
    current = base
    for part in parts:
        candidate = current / part
        if candidate.exists():
            current = candidate
            continue
        try:
            match = next((p for p in current.iterdir() if p.name.lower() == part.lower()), None)
        except OSError:
            return None
        if match is None:
            return None
        current = match
    return current


def dicomdir_files(index: Path) -> list[Path]:
    """Files referenced by a DICOMDIR (DICOM-Viewer ``sources``), restricted to the DICOMDIR's folder."""
    root = index.parent.resolve()
    try:
        records = pydicom.dcmread(index, force=True).get("DirectoryRecordSequence", [])
    except Exception:
        return []
    found: list[Path] = []
    seen: set[Path] = set()
    for item in records:
        parts = item.get("ReferencedFileID")
        if not parts:
            continue
        parts = [str(parts)] if isinstance(parts, str) else [str(p) for p in parts]
        path = _case_insensitive(root, parts)
        if path is None:
            continue
        path = path.resolve()
        if path.is_relative_to(root) and path.is_file() and path not in seen:
            seen.add(path)
            found.append(path)
    return found


def is_zip(path: Path) -> bool:
    try:
        with path.open("rb") as handle:
            return handle.read(4) == b"PK\x03\x04"
    except OSError:
        return False


def extract_zip(archive: Path, dest: Path) -> Path:
    """Safe extraction: no path traversal, size/ratio limits checked while copying."""
    dest.mkdir(parents=True, exist_ok=True)
    total = 0
    try:
        with zipfile.ZipFile(archive) as bundle:
            members = [m for m in bundle.infolist() if not m.is_dir()]
            if len(members) > ZIP_MAX_ENTRIES:
                raise ImportInputError("zip has too many entries")
            for member in members:
                if member.flag_bits & 0x1:
                    raise ImportInputError("encrypted zip entries are not supported")
                if member.file_size > ZIP_MAX_ENTRY:
                    raise ImportInputError("zip entry too large")
                ratio = member.file_size / max(member.compress_size, 1)
                if member.file_size > 64 * 1024 * 1024 and ratio > ZIP_MAX_RATIO:
                    raise ImportInputError("zip entry compression ratio too high")
                try:
                    rel = clean_relpath(member.filename)
                except ValueError:
                    continue
                target = dest.joinpath(*rel.parts)
                if not target.resolve().is_relative_to(dest.resolve()):
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                written = 0
                with bundle.open(member) as source, target.open("wb") as out:
                    while chunk := source.read(CHUNK):
                        written += len(chunk)
                        total += len(chunk)
                        if written > member.file_size + CHUNK or total > ZIP_MAX_TOTAL:
                            raise ImportInputError("zip content larger than declared")
                        out.write(chunk)
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, EOFError, NotImplementedError) as exc:
        raise ImportInputError("zip archive could not be read") from exc
    return dest


def discover(root: Path, staging: Path) -> Iterator[Path]:
    """Candidate files below ``root`` (file or folder). ZIPs are extracted into ``staging`` (one level)."""
    if root.is_file():
        if is_zip(root):
            extracted = extract_zip(root, staging / f"zip-{new_id()[:8]}")
            yield from _discover_dir(extracted, staging, allow_zip=False)
        elif root.name.upper() == "DICOMDIR":
            yield from _discover_dir(root.parent, staging, allow_zip=False)
        else:
            yield root
        return
    if root.is_dir():
        yield from _discover_dir(root, staging, allow_zip=True)
        return
    raise ImportInputError("import path not found")


def _discover_dir(root: Path, staging: Path, *, allow_zip: bool) -> Iterator[Path]:
    seen: set[Path] = set()
    files = sorted(p for p in root.rglob("*") if p.is_file())
    for index in (p for p in files if p.name.upper() == "DICOMDIR"):
        for path in dicomdir_files(index):
            if path not in seen:
                seen.add(path)
                yield path
    for path in files:
        resolved = path.resolve()
        if resolved in seen or path.name.upper() == "DICOMDIR":
            continue
        seen.add(resolved)
        if allow_zip and path.suffix.lower() == ".zip" and is_zip(path):
            extracted = extract_zip(path, staging / f"zip-{new_id()[:8]}")
            yield from _discover_dir(extracted, staging, allow_zip=False)
        elif dicom.looks_like_dicom(path):
            yield path


# --- import ---------------------------------------------------------------------------------------
def _copy_hashed(source: Path, dest: Path) -> tuple[str, int]:
    hasher, size = hashlib.sha256(), 0
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    with source.open("rb") as src, tmp.open("wb") as out:
        while chunk := src.read(CHUNK):
            hasher.update(chunk)
            size += len(chunk)
            out.write(chunk)
    tmp.replace(dest)
    make_read_only(dest)
    return hasher.hexdigest(), size


def _file_sha(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            hasher.update(chunk)
    return hasher.hexdigest()


class ImportRun:
    """One import into one person. ``progress`` (optional) is called every ``progress_every`` files and per
    phase; the job handler commits there. ``checkpoint`` (optional, e.g. ``session.commit``) is called after
    each file's rows and before thumbnails, so header reads, hashing, copying and rendering never run inside an
    open write transaction (that would block every upload meanwhile). Without both nothing is committed (caller
    commits)."""

    def __init__(
        self,
        session: Session,
        person: Person,
        settings: Settings,
        *,
        progress: ProgressFn | None = None,
        progress_every: int = 25,
        thumbnails: bool = True,
        checkpoint: Callable[[], None] | None = None,
    ) -> None:
        self.session = session
        self.person = person
        self.settings = settings
        self.progress = progress
        self.progress_every = max(1, progress_every)
        self.thumbnails = thumbnails
        self.checkpoint = checkpoint
        self.stats = ImportStats()
        self.studies: dict[str, ImagingStudy] = {}
        self.series: dict[tuple[str, str], ImagingSeries] = {}
        self.touched_series: set[str] = set()
        self.touched_studies: set[str] = set()
        self.seen_sops: set[str] = set()

    def _report(self, phase: str) -> None:
        if self.progress is not None:
            self.progress(self.stats, phase)

    def _checkpoint(self) -> None:
        if self.checkpoint is not None:
            self.checkpoint()

    def run(self, roots: list[Path], staging: Path) -> ImportStats:
        staging.mkdir(parents=True, exist_ok=True)
        try:
            self._report("scan")
            candidates: list[Path] = []
            for root in roots:
                candidates.extend(discover(root, staging))
            self.stats.total = len(candidates)
            self._report("import")
            for number, path in enumerate(candidates, start=1):
                self._import_file(path)
                self._checkpoint()
                self.stats.processed = number
                if number % self.progress_every == 0:
                    self.session.flush()
                    self._report("import")
            self.session.flush()
            self._report("index")
            self.finalize()
            self.session.flush()
            self._checkpoint()  # removing the staging folder below runs without the write lock
            self.stats.study_ids = sorted(self.touched_studies)
            return self.stats
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    # -- per file --------------------------------------------------------------------------------
    def _study_path(self, header: dicom.InstanceHeader) -> str:
        """Readable folder for a new study, from the first object seen (date, modality, description or body
        part). Only image objects name the modality; a presentation state first falls back to "bildgebung"."""
        modality = header.modality if header.kind == "image" else None
        text = header.study_description or header.body_part
        for length in (8, 16):
            path = study_relpath(
                self.person.slug,
                study_folder_name(header.study_uid, header.study_date, modality, text, hash_length=length),
            )
            if self.session.scalar(select(ImagingStudy.id).where(ImagingStudy.storage_path == path)) is None:
                return path
        return study_relpath(self.person.slug, legacy_study_folder(header.study_uid))  # unique by constraint

    def _known_study(self, header: dicom.InstanceHeader) -> ImagingStudy | None:
        """The person's study of this object, if it exists (read only)."""
        study = self.studies.get(header.study_uid)
        if study is None:
            study = self.session.scalar(
                select(ImagingStudy).where(
                    ImagingStudy.person_id == self.person.id, ImagingStudy.study_uid == header.study_uid
                )
            )
        return study

    def _study(self, header: dicom.InstanceHeader, study: ImagingStudy | None, storage_path: str) -> ImagingStudy:
        """Create the study (at ``storage_path``) or complete the known one."""
        if study is None:
            study = ImagingStudy(
                person_id=self.person.id,
                study_uid=header.study_uid,
                study_date=header.study_date,
                study_time=header.study_time or None,
                description=header.study_description,
                modalities=[],
                accession_number=header.accession_number or None,
                institution=header.institution or None,
                storage_path=storage_path,
            )
            self.session.add(study)
            self.session.flush()
        else:
            study.study_date = study.study_date or header.study_date
            study.description = study.description or header.study_description
            study.institution = study.institution or header.institution or None
        self.studies[header.study_uid] = study
        return study

    def _series(self, study: ImagingStudy, header: dicom.InstanceHeader) -> ImagingSeries:
        key = (study.id, header.series_uid)
        series = self.series.get(key)
        if series is None:
            series = self.session.scalar(
                select(ImagingSeries).where(
                    ImagingSeries.study_id == study.id, ImagingSeries.series_uid == header.series_uid
                )
            )
        if series is None:
            series = ImagingSeries(
                person_id=self.person.id,
                study_id=study.id,
                series_uid=header.series_uid,
                series_number=header.series_number,
                description=header.series_description,
                modality=header.modality,
                body_part=header.body_part or None,
                is_image=header.kind == "image",
                rows=header.rows,
                columns=header.columns,
                pixel_spacing=header.pixel_spacing,
                slice_thickness=header.slice_thickness,
                photometric=header.photometric or None,
                color=header.color,
                transfer_syntax=header.transfer_syntax or None,
                compressed=header.compressed,
                windows=header.windows,
            )
            self.session.add(series)
            self.session.flush()
        self.series[key] = series
        return series

    def _import_file(self, path: Path) -> None:
        try:
            ds = dicom.read_header(path)
            if ds is None:
                return
            header = dicom.parse_header(ds)
        except Exception:
            self.stats.errors += 1
            log.debug("Unreadable DICOM header", exc_info=True)
            return
        if header.reason == "dicomdir":
            return
        if header.kind == "other":
            self.stats.skipped += 1
            self.stats.skip_reasons[header.reason or "other"] += 1
            return
        if header.sop_uid in self.seen_sops or self.session.scalar(
            select(ImagingInstance.id).where(
                ImagingInstance.person_id == self.person.id, ImagingInstance.sop_uid == header.sop_uid
            )
        ):
            self.stats.duplicates += 1
            return
        try:
            # Slow file work first (hashing, copying), database rows afterwards: nothing is written before the copy,
            # so no write transaction is open while it runs (the previous file's rows are already committed).
            known = self._known_study(header)
            storage_path = known.storage_path if known is not None else self._study_path(header)
            relpath = instance_relpath(
                storage_path,
                header.series_uid,
                header.series_number,
                header.sop_uid,
                header.instance_number,
            )
            dest = self.settings.data_dir / relpath
            if dest.exists() and _file_sha(dest) != _file_sha(path):  # never overwrite an original
                relpath = relpath.replace(".dcm", f"_{new_id()[:8]}.dcm")
                dest = self.settings.data_dir / relpath
            if dest.exists():
                sha, size = _file_sha(dest), dest.stat().st_size  # leftover of an interrupted run
            else:
                sha, size = _copy_hashed(path, dest)
            study = self._study(header, known, storage_path)
            series = self._series(study, header)
            instance = ImagingInstance(
                person_id=self.person.id,
                series_id=series.id,
                sop_uid=header.sop_uid,
                sop_class_uid=header.sop_class_uid or None,
                instance_number=header.instance_number,
                frame_count=header.frame_count if header.kind == "image" else 0,
                file_path=relpath,
                sha256=sha,
                size_bytes=size,
                rows=header.rows,
                columns=header.columns,
                color=header.color,
                position=header.position,
                orientation=header.orientation,
                distance=header.distance,
                plane=header.plane,
                pixel_spacing=header.pixel_spacing,
                window_center=header.window_center,
                window_width=header.window_width,
                voi_function=header.voi_function,
                rescale_slope=header.rescale_slope,
                rescale_intercept=header.rescale_intercept,
                transfer_syntax=header.transfer_syntax or None,
            )
            if header.kind == "presentation":
                instance.presentation_refs = {
                    "created": header.presentation_created,
                    "refs": [
                        {"sop": w.sop_uid, "frame": w.frame, "center": w.center, "width": w.width, "fn": w.function}
                        for w in header.presentation_windows
                    ],
                }
                series.is_image = False
                self.stats.presentation_states += 1
            self.session.add(instance)
            self.seen_sops.add(header.sop_uid)
            self.touched_series.add(series.id)
            self.touched_studies.add(study.id)
            self.stats.new_instances += 1
        except OSError:
            self.stats.errors += 1
            log.debug("Copying a DICOM file failed", exc_info=True)

    # -- after all files -------------------------------------------------------------------------
    def finalize(self) -> None:
        for series_id in sorted(self.touched_series):
            series = self.session.get(ImagingSeries, series_id)
            if series is not None:
                reindex_series(self.session, series)
                render.drop_thumbnails(self.settings, series)
        for study_id in sorted(self.touched_studies):
            study = self.session.get(ImagingStudy, study_id)
            if study is not None:
                apply_presentation_states(self.session, study)
                refresh_study(self.session, study)
        if self.thumbnails:
            self.session.flush()
            self._checkpoint()  # the index is written; frame decoding and PNG encoding run without the write lock
            for series_id in sorted(self.touched_series):
                series = self.session.get(ImagingSeries, series_id)
                if series is not None and series.is_image and series.frame_count:
                    try:
                        render.ensure_thumbnail(self.session, self.settings, series)
                    except Exception:  # thumbnails are optional; created again on request
                        log.debug("Thumbnail failed", exc_info=True)


def _sort_instances(instances: list[ImagingInstance]) -> tuple[list[ImagingInstance], str]:
    """DICOM-Viewer order: instance number (acquisition order) if complete, else position along the normal
    for single-plane series, else file order."""
    planes = {i.plane for i in instances}
    if instances and all(i.instance_number is not None for i in instances):
        return sorted(instances, key=lambda i: (i.instance_number or 0, i.sop_uid)), "instance"
    if instances and all(i.distance is not None for i in instances) and len(planes) == 1:
        return sorted(instances, key=lambda i: (i.distance or 0.0, i.sop_uid)), "position"
    return sorted(instances, key=lambda i: (i.file_path, i.sop_uid)), "file"


def reindex_series(session: Session, series: ImagingSeries) -> None:
    instances = list(session.scalars(select(ImagingInstance).where(ImagingInstance.series_id == series.id)))
    series.instance_count = len(instances)
    if not series.is_image:
        series.frame_count = 0
        return
    ordered, mode = _sort_instances(instances)
    offset = 0
    for instance in ordered:
        instance.frame_offset = offset
        offset += max(instance.frame_count, 0)
    series.frame_count = offset
    series.sort_mode = mode
    planes = {i.plane for i in ordered if i.plane}
    series.orientation = planes.pop() if len(planes) == 1 else ("mixed" if planes else "")
    series.color = any(i.color for i in ordered)
    middle = ordered[len(ordered) // 2] if ordered else None
    if middle is not None:
        series.window_center = middle.window_center
        series.window_width = middle.window_width
        series.voi_function = middle.voi_function
        series.rows, series.columns = middle.rows, middle.columns
        series.pixel_spacing = middle.pixel_spacing or series.pixel_spacing


def apply_presentation_states(session: Session, study: ImagingStudy) -> None:
    """Softcopy VOI LUTs of all PR objects of the study -> ``presentation_windows`` of referenced images.
    Later PRs (creation date/time) win, like in DICOM-Viewer."""
    series_ids = [s.id for s in study.series]
    if not series_ids:
        return
    rows = list(
        session.scalars(
            select(ImagingInstance).where(
                ImagingInstance.series_id.in_(series_ids), ImagingInstance.presentation_refs.is_not(None)
            )
        )
    )
    rows.sort(key=lambda r: (str((r.presentation_refs or {}).get("created", "")), r.created_at))
    windows: dict[str, dict[str, Any]] = {}
    for row in rows:
        for ref in (row.presentation_refs or {}).get("refs", []):
            key = "*" if ref.get("frame") is None else str(int(ref["frame"]))
            windows.setdefault(str(ref.get("sop")), {})[key] = [ref.get("center"), ref.get("width"), ref.get("fn")]
    if not windows:
        return
    images = session.scalars(
        select(ImagingInstance).where(
            ImagingInstance.series_id.in_(series_ids), ImagingInstance.sop_uid.in_(list(windows))
        )
    )
    for image in images:
        image.presentation_windows = windows[image.sop_uid]


def refresh_study(session: Session, study: ImagingStudy) -> None:
    series = list(session.scalars(select(ImagingSeries).where(ImagingSeries.study_id == study.id)))
    images = [s for s in series if s.is_image]
    instances = list(
        session.scalars(select(ImagingInstance).where(ImagingInstance.series_id.in_([s.id for s in series])))
    )
    study.series_count = len(images)
    study.instance_count = sum(s.instance_count for s in images)
    study.frame_count = sum(s.frame_count for s in images)
    study.presentation_states = sum(s.instance_count for s in series if not s.is_image)
    study.size_bytes = sum(i.size_bytes for i in instances)
    study.modalities = sorted({s.modality for s in images if s.modality})


# --- entry points ---------------------------------------------------------------------------------
def import_paths(
    session: Session,
    person: Person,
    settings: Settings,
    paths: list[Path],
    *,
    progress: ProgressFn | None = None,
    thumbnails: bool = True,
    checkpoint: Callable[[], None] | None = None,
) -> ImportStats:
    """Import files/folders/ZIPs synchronously (CLI, demo). The caller commits (``checkpoint``: see ImportRun)."""
    staging = settings.tmp_dir / f"imaging-staging-{new_id()[:12]}"
    run = ImportRun(session, person, settings, progress=progress, thumbnails=thumbnails, checkpoint=checkpoint)
    return run.run(paths, staging)


def import_job(ctx: JobContext) -> dict[str, Any] | None:
    """Job ``imaging.import``: payload ``{"upload_id": ...}``; progress lands in ``job.result``."""
    upload = load_session(ctx.settings, str(ctx.payload.get("upload_id", "")))
    if upload is None:
        raise PermanentJobError("upload session not found")
    person = ctx.session.get(Person, upload.person_id)
    if person is None:
        drop_session(upload)
        raise PermanentJobError("person not found")
    job = ctx.session.get(Job, ctx.job_id)

    def progress(stats: ImportStats, phase: str) -> None:
        if job is not None:
            job.result = stats.as_dict(phase)
        ctx.session.commit()

    run = ImportRun(ctx.session, person, ctx.settings, progress=progress, checkpoint=ctx.session.commit)
    try:
        stats = run.run([upload.files_dir], upload.root / "staging")
    except ImportInputError as exc:
        ctx.session.rollback()
        drop_session(upload)
        raise PermanentJobError(str(exc)) from exc
    ctx.session.commit()  # deleting the upload folder (possibly GBs) must not hold the write lock
    drop_session(upload)
    ctx.log.info("Imaging import done: %d new, %d duplicates", stats.new_instances, stats.duplicates)
    return stats.as_dict("done")
