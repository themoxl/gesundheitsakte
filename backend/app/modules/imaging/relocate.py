"""One-time move of study folders from the old ``<StudyInstanceUID>`` names to readable names (plan.md §5).

Runs at startup (imaging plugin) before the job worker starts. Per study: rename the folder (same file system,
atomic), then rewrite ``storage_path`` and every ``file_path`` and commit. A crash between the two steps is repaired
at the next start (old folder gone, new folder there -> only the paths are rewritten). A study whose folder is
missing, whose target exists already or whose folder is in use stays as it is and is tried again next time; the
app keeps working with the old paths. Logs carry study ids only, never descriptions.
"""

from __future__ import annotations

import logging
from pathlib import PurePosixPath

from sqlalchemy import String, func, literal, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings
from app.modules.imaging.models import ImagingInstance, ImagingSeries, ImagingStudy
from app.modules.imaging.storage import legacy_study_folder, study_folder_name

log = logging.getLogger(__name__)


def is_legacy(storage_path: str, study_uid: str) -> bool:
    return PurePosixPath(storage_path).name == legacy_study_folder(study_uid)


def _primary_series(study: ImagingStudy) -> ImagingSeries | None:
    images = [s for s in study.series if s.is_image]
    images.sort(key=lambda s: (s.series_number is None, s.series_number or 0, s.created_at))
    return images[0] if images else None


def target_path(session: Session, study: ImagingStudy) -> str | None:
    """Readable ``storage_path`` for an old study (same parent folder), or ``None`` if every candidate is taken.
    Uses the DICOM description first; an own title or the body part only when the description is empty."""
    series = _primary_series(study)
    modality = series.modality if series else next(iter(study.modalities or []), None)
    text = study.description or study.title or (series.body_part if series else None)
    parent = PurePosixPath(study.storage_path).parent
    for length in (8, 16):
        path = str(parent / study_folder_name(study.study_uid, study.study_date, modality, text, hash_length=length))
        taken = session.scalar(
            select(ImagingStudy.id).where(ImagingStudy.storage_path == path, ImagingStudy.id != study.id)
        )
        if taken is None:
            return path
    return None


def _rewrite_paths(session: Session, study: ImagingStudy, target: str) -> None:
    old_prefix = f"{study.storage_path}/"
    series_ids = select(ImagingSeries.id).where(ImagingSeries.study_id == study.id)
    session.execute(
        update(ImagingInstance)
        .where(
            ImagingInstance.series_id.in_(series_ids),
            ImagingInstance.file_path.startswith(old_prefix, autoescape=True),
        )
        .values(
            file_path=literal(f"{target}/", String)
            + func.substr(ImagingInstance.file_path, len(old_prefix) + 1, type_=String)
        )
        .execution_options(synchronize_session=False)
    )
    study.storage_path = target


def relocate_study(session: Session, settings: Settings, study: ImagingStudy) -> bool:
    """Move one old study folder to its readable name and commit. ``False`` = left unchanged."""
    target = target_path(session, study)
    if target is None:
        log.warning("Imaging study %s: no free readable folder name, keeping the old folder", study.id)
        return False
    old, new = settings.data_dir / study.storage_path, settings.data_dir / target
    if old.is_dir() and not new.exists():
        old.rename(new)
    elif old.exists() or not new.is_dir():
        log.warning("Imaging study %s: folder missing or target exists, keeping the old folder", study.id)
        return False
    # else: an earlier run renamed the folder but stopped before the commit -> only the paths are missing
    _rewrite_paths(session, study, target)
    session.commit()
    return True


def relocate_legacy_studies(session: Session, settings: Settings) -> int:
    """Rename all study folders that still carry the bare UID. Returns the number of studies moved."""
    rows = session.execute(select(ImagingStudy.id, ImagingStudy.storage_path, ImagingStudy.study_uid)).all()
    moved = 0
    for study_id, storage_path, study_uid in rows:
        if not is_legacy(storage_path, study_uid):
            continue
        study = session.get(ImagingStudy, study_id)
        if study is None:
            continue
        try:
            moved += relocate_study(session, settings, study)
        except (OSError, SQLAlchemyError):
            session.rollback()
            log.warning("Imaging study %s: folder could not be moved (in use?), retrying at next start", study_id)
    if moved:
        log.info("Imaging: %d study folder(s) renamed to readable names", moved)
    return moved
