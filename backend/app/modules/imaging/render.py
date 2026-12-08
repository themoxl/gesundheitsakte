"""Frame lookup, thumbnails and PNG previews for indexed series (uses :mod:`.dicom`). Color frames come out in
true color (a window is ignored), grayscale frames windowed."""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.modules.imaging import dicom
from app.modules.imaging.models import ImagingInstance, ImagingSeries
from app.modules.imaging.storage import derived_series_dir

log = logging.getLogger(__name__)

THUMB_SIDE = 160
PREVIEW_MAX_SIDE = 2048


def frame_ref(session: Session, series: ImagingSeries, index: int) -> tuple[ImagingInstance, int]:
    """Instance holding stack position ``index`` and the frame number inside that instance."""
    if index < 0 or index >= series.frame_count:
        raise IndexError("frame index out of range")
    instance = session.scalar(
        select(ImagingInstance)
        .where(ImagingInstance.series_id == series.id, ImagingInstance.frame_offset <= index)
        .order_by(ImagingInstance.frame_offset.desc())
        .limit(1)
    )
    if instance is None or index >= instance.frame_offset + instance.frame_count:
        raise IndexError("frame index out of range")
    return instance, index - instance.frame_offset


def presentation_for(instance: ImagingInstance, frame: int) -> tuple[float, float, str] | None:
    if instance.color:
        return None
    windows = instance.presentation_windows or {}
    spec = windows.get(str(frame)) or windows.get("*")
    if not spec:
        return None
    try:
        return float(spec[0]), float(spec[1]), dicom.voi_function(spec[2])
    except (TypeError, ValueError, IndexError):
        return None


def load_frame(
    session: Session, settings: Settings, series: ImagingSeries, index: int
) -> tuple[np.ndarray, dicom.FrameMeta, ImagingInstance, int]:
    instance, frame = frame_ref(session, series, index)
    path = settings.data_dir / instance.file_path
    values, meta = dicom.decode_frame(path, frame, presentation_for(instance, frame))
    return values, meta, instance, frame


def thumbnail_path(settings: Settings, series: ImagingSeries) -> Path:
    return derived_series_dir(settings, series.person_id, series.id) / f"thumb-{series.frame_count}.png"


def drop_thumbnails(settings: Settings, series: ImagingSeries) -> None:
    directory = derived_series_dir(settings, series.person_id, series.id)
    if directory.is_dir():
        for path in directory.glob("thumb-*.png"):
            path.unlink(missing_ok=True)


def ensure_thumbnail(session: Session, settings: Settings, series: ImagingSeries) -> Path:
    """PNG of the middle frame, cached under ``derived/<person_id>/imaging/<series_id>/``."""
    out = thumbnail_path(settings, series)
    if out.exists():
        return out
    values, meta, _instance, _frame = load_frame(session, settings, series, series.frame_count // 2)
    image = dicom.display_image(values, meta, THUMB_SIDE)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    tmp.write_bytes(dicom.png_bytes(image))
    tmp.replace(out)
    return out


def preview_png(
    session: Session,
    settings: Settings,
    series: ImagingSeries,
    index: int,
    window: tuple[float, float] | None = None,
    max_side: int = 1024,
) -> tuple[bytes, dicom.FrameMeta, ImagingInstance, int]:
    values, meta, instance, frame = load_frame(session, settings, series, index)
    image = dicom.display_image(values, meta, max(32, min(max_side, PREVIEW_MAX_SIDE)), window)
    return dicom.png_bytes(image), meta, instance, frame


def frame_image(
    session: Session, settings: Settings, series: ImagingSeries, index: int, fmt: str = "png"
) -> tuple[bytes, str, dicom.FrameMeta, ImagingInstance, int]:
    """One frame at its native matrix as PNG/WebP: true color, or grayscale in its default window."""
    values, meta, instance, frame = load_frame(session, settings, series, index)
    data, media_type = dicom.image_bytes(dicom.to_image(values, meta), fmt)
    return data, media_type, meta, instance, frame
