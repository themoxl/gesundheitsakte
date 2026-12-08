"""Router, mounted at ``/api/v1/imaging``.

Studies/series index, frames as binary float32 (``X-*`` headers like DICOM-Viewer) or - for color series - as
PNG/WebP images (``/frames/{index}/image``), PNG previews and thumbnails, chunked uploads (folder/ZIP) feeding the
``imaging.import`` job, report links and the AI source basket (preview -> ask). Review data (marks, comments,
checklist, progress, own summary, JSON backup) comes from :mod:`app.modules.imaging.review_api`. Every route
checks person access (403 ``person_access_denied``).
"""

from __future__ import annotations

import re
import shutil
from collections.abc import Sequence
from typing import Annotated, Literal

import pydicom
from fastapi import APIRouter, File, Form, Query, Request, Response, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.orm import Session

from app.core.ai import egress
from app.core.ai.api import provider_error, run_async
from app.core.ai.contract import AiChatResult, AiExtractResult, ProviderError
from app.core.ai.models import AiEgress, AiProviderConfig
from app.core.ai.schemas import AiPreviewRead
from app.core.auth import CurrentUser, ReadablePerson, require_person_access
from app.core.auth.models import User
from app.core.jobs.service import enqueue
from app.core.links.api import create_link
from app.core.links.models import Link
from app.core.notes.api import resolve_target
from app.core.notes.models import Note
from app.core.settings.service import get_setting
from app.db import SessionDep
from app.deps import RegistryDep, SettingsDep
from app.errors import ApiError, bad_request, conflict, not_found
from app.i18n import normalize_lang
from app.modules.imaging import ai, dicom, render
from app.modules.imaging.importer import IMPORT_JOB
from app.modules.imaging.models import ImagingComment, ImagingSeries, ImagingStudy
from app.modules.imaging.review_api import router as review_router
from app.modules.imaging.schemas import (
    ImagingAiAnswer,
    ImagingAiAskRequest,
    ImagingAiPoint,
    ImagingAiPreviewRequest,
    ImagingSeriesRead,
    ImportStarted,
    InfoTag,
    SeriesInfo,
    StudyDetail,
    StudyLinkCreate,
    StudyLinkRead,
    StudyRead,
    StudyUpdate,
    UploadFilesResult,
    UploadSessionCreate,
    UploadSessionRead,
    WindowPreset,
)
from app.modules.imaging.storage import (
    MAX_FILES_PER_SESSION,
    MAX_REQUEST_BYTES,
    MAX_SESSION_BYTES,
    UploadError,
    UploadSession,
    create_session,
    derived_series_dir,
    drop_session,
    load_session,
    mark_committed,
    remove_tree,
)
from app.plugins import Registry
from app.schemas import Page

router = APIRouter()
API = "/api/v1/imaging"
OCTET = {"application/octet-stream": {}}
PNG = {"image/png": {}}
IMAGE = {"image/png": {}, "image/webp": {}}
FRAME_CACHE_CONTROL = "private, max-age=3600"

# Info tab: technical tags only - no patient identifiers (name, id, birth date, address ...)
INFO_KEYWORDS = (
    "Modality",
    "StudyDate",
    "StudyTime",
    "StudyDescription",
    "SeriesDescription",
    "SeriesNumber",
    "InstanceNumber",
    "AcquisitionNumber",
    "BodyPartExamined",
    "ProtocolName",
    "SequenceName",
    "ScanningSequence",
    "SequenceVariant",
    "MRAcquisitionType",
    "MagneticFieldStrength",
    "RepetitionTime",
    "EchoTime",
    "InversionTime",
    "FlipAngle",
    "EchoTrainLength",
    "NumberOfAverages",
    "KVP",
    "ExposureTime",
    "XRayTubeCurrent",
    "ConvolutionKernel",
    "ContrastBolusAgent",
    "SliceThickness",
    "SpacingBetweenSlices",
    "SliceLocation",
    "PixelSpacing",
    "Rows",
    "Columns",
    "NumberOfFrames",
    "ImageOrientationPatient",
    "ImagePositionPatient",
    "ImageType",
    "PhotometricInterpretation",
    "SamplesPerPixel",
    "PlanarConfiguration",
    "BurnedInAnnotation",
    "BitsStored",
    "WindowCenter",
    "WindowWidth",
    "WindowCenterWidthExplanation",
    "VOILUTFunction",
    "RescaleSlope",
    "RescaleIntercept",
    "RescaleType",
    "Manufacturer",
    "ManufacturerModelName",
    "SoftwareVersions",
    "InstitutionName",
    "SOPClassUID",
    "SOPInstanceUID",
    "SeriesInstanceUID",
    "StudyInstanceUID",
)
LOCALIZER_RE = re.compile(r"locali|scout|survey|pilot|übersicht", re.IGNORECASE)


# --- helpers --------------------------------------------------------------------------------------
def _get_study(session: Session, user: User, study_id: str, *, write: bool = False) -> ImagingStudy:
    study = session.get(ImagingStudy, study_id)
    if study is None:
        raise not_found("study")
    require_person_access(session, user, study.person_id, write=write)
    return study


def _get_series(session: Session, user: User, series_id: str) -> ImagingSeries:
    series = session.get(ImagingSeries, series_id)
    if series is None or not series.is_image:
        raise not_found("series")
    require_person_access(session, user, series.person_id)
    return series


def series_label(series: ImagingSeries) -> str:
    if series.description:
        return series.description
    return f"Serie {series.series_number}" if series.series_number is not None else "Serie"


def preferred_series(series: Sequence[ImagingSeries]) -> ImagingSeries | None:
    """DICOM-Viewer ``startingSeries``: FLAIR axial, then FLAIR/T2, then any stack that is not a localizer.
    Grayscale series come first; color series (3D renderings, screenshots) only if there is nothing else."""
    images = [s for s in series if s.is_image and s.frame_count]
    images = [s for s in images if not s.color] or images
    text = lambda s: f"{s.description} {s.orientation}"  # noqa: E731
    return (
        next((s for s in images if re.search("flair", s.description, re.I) and s.orientation == "axial"), None)
        or next(
            (
                s
                for s in images
                if re.search("flair|t2", s.description, re.I) and not LOCALIZER_RE.search(text(s)) and s.frame_count > 1
            ),
            None,
        )
        or next((s for s in images if s.frame_count > 1 and not LOCALIZER_RE.search(text(s))), None)
        or (images[0] if images else None)
    )


def to_series_read(series: ImagingSeries) -> ImagingSeriesRead:
    return ImagingSeriesRead(
        id=series.id,
        study_id=series.study_id,
        person_id=series.person_id,
        series_uid=series.series_uid,
        series_number=series.series_number,
        description=series.description,
        label=series_label(series),
        modality=series.modality,
        body_part=series.body_part,
        orientation=series.orientation,
        frame_count=series.frame_count,
        instance_count=series.instance_count,
        rows=series.rows,
        columns=series.columns,
        pixel_spacing=series.pixel_spacing,
        slice_thickness=series.slice_thickness,
        window_center=series.window_center,
        window_width=series.window_width,
        voi_function=series.voi_function,
        windows=[WindowPreset.model_validate(w) for w in series.windows or []],
        photometric=series.photometric,
        color=series.color,
        transfer_syntax=series.transfer_syntax,
        compressed=series.compressed,
        sort_mode=series.sort_mode,
        thumbnail_url=f"{API}/series/{series.id}/thumbnail",
        created_at=series.created_at,
    )


def study_label(study: ImagingStudy) -> str:
    return study.title or study.description or " / ".join(study.modalities) or "Untersuchung"


def _link_filter(study: ImagingStudy):
    return or_(
        and_(Link.from_type == "imaging_study", Link.from_id == study.id),
        and_(Link.to_type == "imaging_study", Link.to_id == study.id),
    )


def to_study_read(session: Session, study: ImagingStudy, cls: type[StudyRead] = StudyRead) -> StudyRead:
    reports = session.scalar(select(func.count()).select_from(Link).where(_link_filter(study))) or 0
    preferred = preferred_series(study.series)
    return cls(
        id=study.id,
        person_id=study.person_id,
        study_uid=study.study_uid,
        study_date=study.study_date,
        study_time=study.study_time,
        description=study.description,
        title=study.title,
        label=study_label(study),
        modalities=list(study.modalities or []),
        accession_number=study.accession_number,
        institution=study.institution,
        series_count=study.series_count,
        instance_count=study.instance_count,
        frame_count=study.frame_count,
        presentation_states=study.presentation_states,
        size_bytes=study.size_bytes,
        storage_path=study.storage_path,
        report_count=reports,
        thumbnail_url=f"{API}/series/{preferred.id}/thumbnail" if preferred else None,
        created_at=study.created_at,
        updated_at=study.updated_at,
    )


def _lang(session: Session, user: User) -> str:
    return normalize_lang(get_setting(session, "language", user.id))


# --- studies --------------------------------------------------------------------------------------
@router.get("/studies", response_model=Page[StudyRead])
def list_studies(
    person: ReadablePerson,
    session: SessionDep,
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
) -> Page[StudyRead]:
    query = select(ImagingStudy).where(ImagingStudy.person_id == person.id)
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = session.scalars(
        query.order_by(ImagingStudy.study_date.desc().nulls_last(), ImagingStudy.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return Page(items=[to_study_read(session, s) for s in rows], total=total)


@router.get("/studies/{study_id}", response_model=StudyDetail)
def get_study(study_id: str, user: CurrentUser, session: SessionDep) -> StudyDetail:
    study = _get_study(session, user, study_id)
    detail = to_study_read(session, study, StudyDetail)
    assert isinstance(detail, StudyDetail)
    images = sorted(
        (s for s in study.series if s.is_image), key=lambda s: (s.series_number is None, s.series_number or 0)
    )
    detail.series = [to_series_read(s) for s in images]
    return detail


@router.patch("/studies/{study_id}", response_model=StudyRead)
def update_study(study_id: str, body: StudyUpdate, user: CurrentUser, session: SessionDep) -> StudyRead:
    study = _get_study(session, user, study_id, write=True)
    if "title" in body.model_fields_set:
        study.title = (body.title or "").strip() or None
    session.commit()
    return to_study_read(session, study)


@router.delete("/studies/{study_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_study(study_id: str, user: CurrentUser, session: SessionDep, settings: SettingsDep) -> None:
    """Delete index rows, originals, derived files and the notes/links attached to the study (explicit). The review
    data (marks, comments, checklist, progress, own summary) goes with the study (``ON DELETE CASCADE``)."""
    study = _get_study(session, user, study_id, write=True)
    series_ids = [s.id for s in study.series]
    comment_ids = list(session.scalars(select(ImagingComment.id).where(ImagingComment.study_id == study.id)))
    for series_id in series_ids:
        remove_tree(derived_series_dir(settings, study.person_id, series_id))
    session.execute(
        delete(Note).where(
            or_(
                and_(Note.target_type == "imaging_study", Note.target_id == study.id),
                and_(Note.target_type == "imaging_series", Note.target_id.in_(series_ids)),
                and_(Note.target_type == "imaging_comment", Note.target_id.in_(comment_ids)),
            )
        )
    )
    session.execute(delete(Link).where(_link_filter(study)))
    session.execute(
        delete(Link).where(
            or_(
                and_(Link.from_type == "imaging_comment", Link.from_id.in_(comment_ids)),
                and_(Link.to_type == "imaging_comment", Link.to_id.in_(comment_ids)),
            )
        )
    )
    storage = settings.data_dir / study.storage_path
    session.delete(study)
    session.commit()
    remove_tree(storage)
    dicom.FRAME_CACHE.clear()


@router.get("/studies/{study_id}/links", response_model=Page[StudyLinkRead])
def list_study_links(study_id: str, user: CurrentUser, session: SessionDep, registry: RegistryDep):
    """Reports and procedures linked to the study (either direction), resolved via the entity registry.
    Unknown types (module not installed) are returned with ``available=False``."""
    study = _get_study(session, user, study_id)
    items = [
        _link_read(session, registry, study, link) for link in session.scalars(select(Link).where(_link_filter(study)))
    ]
    return Page(items=items, total=len(items))


def _link_read(session: Session, registry: Registry, study: ImagingStudy, link: Link) -> StudyLinkRead:
    outgoing = link.from_type == "imaging_study" and link.from_id == study.id
    other_type, other_id = (link.to_type, link.to_id) if outgoing else (link.from_type, link.from_id)
    entity = registry.resolve_entity(session, other_type, other_id)
    available = entity is not None and entity.person_id in (None, study.person_id)
    return StudyLinkRead(
        link_id=link.id,
        relation=link.relation,
        direction="out" if outgoing else "in",
        type=other_type,
        id=other_id,
        label=(entity.label if entity and available else "") or other_type,
        url=entity.url if entity and available else None,
        available=available,
    )


@router.post("/studies/{study_id}/links", response_model=StudyLinkRead, status_code=status.HTTP_201_CREATED)
def create_study_link(
    study_id: str, body: StudyLinkCreate, user: CurrentUser, session: SessionDep, registry: RegistryDep
) -> StudyLinkRead:
    """Link a report (``document``) or another entity to the study: ``imaging_study --relation--> target``."""
    study = _get_study(session, user, study_id, write=True)
    target_person = resolve_target(session, registry, user, body.to_type, body.to_id, write=False)
    if target_person is not None and target_person != study.person_id:
        raise bad_request("cross_person_link", "Links between different persons are not allowed")
    link = create_link(
        session,
        from_type="imaging_study",
        from_id=study.id,
        to_type=body.to_type,
        to_id=body.to_id,
        relation=body.relation,
        person_id=study.person_id,
        created_by=user.id,
    )
    session.commit()
    return _link_read(session, registry, study, link)


# --- series / frames ------------------------------------------------------------------------------
@router.get("/series/{series_id}", response_model=ImagingSeriesRead)
def get_series(series_id: str, user: CurrentUser, session: SessionDep) -> ImagingSeriesRead:
    return to_series_read(_get_series(session, user, series_id))


def _frame_error(exc: Exception) -> ApiError:
    if isinstance(exc, IndexError):
        return ApiError(404, "frame_not_found", "Frame index out of range")
    return ApiError(422, "frame_decode_failed", "The frame could not be decoded as an image")


@router.get("/series/{series_id}/info", response_model=SeriesInfo)
def series_info(
    series_id: str, user: CurrentUser, session: SessionDep, settings: SettingsDep, index: int = Query(0, ge=0)
) -> SeriesInfo:
    """Technical DICOM tags of the image at stack position ``index`` (no patient identifiers)."""
    series = _get_series(session, user, series_id)
    try:
        instance, frame = render.frame_ref(session, series, min(index, max(series.frame_count - 1, 0)))
    except IndexError as exc:
        raise _frame_error(exc) from exc
    tags: list[InfoTag] = []
    try:
        ds = pydicom.dcmread(settings.data_dir / instance.file_path, stop_before_pixels=True, force=True)
    except Exception:
        ds = None
    if ds is not None:
        meta = getattr(ds, "file_meta", None)
        syntax = meta.get("TransferSyntaxUID") if meta is not None else None
        if syntax is not None:
            tags.append(InfoTag(tag="(0002,0010)", keyword="TransferSyntaxUID", value=f"{syntax.name}"))
        for keyword in INFO_KEYWORDS:
            element = ds.data_element(keyword) if keyword in ds else None
            if element is None or element.VR == "SQ":
                continue
            value = element.value
            if isinstance(value, bytes):
                continue
            rendered = " \\ ".join(str(v) for v in value) if isinstance(value, list | tuple) else str(value)
            uid_name = getattr(value, "name", None) if keyword.endswith("UID") else None
            if isinstance(uid_name, str) and uid_name != str(value):
                rendered = f"{value} ({uid_name})"
            tag = f"({element.tag.group:04X},{element.tag.element:04X})"
            tags.append(InfoTag(tag=tag, keyword=keyword, value=rendered[:300]))
    return SeriesInfo(
        series=to_series_read(series),
        index=index,
        instance_number=instance.instance_number,
        sop_uid=instance.sop_uid,
        frame=frame,
        tags=tags,
    )


@router.get("/series/{series_id}/thumbnail", response_class=FileResponse, responses={200: {"content": PNG}})
def series_thumbnail(series_id: str, user: CurrentUser, session: SessionDep, settings: SettingsDep):
    series = _get_series(session, user, series_id)
    try:
        path = render.ensure_thumbnail(session, settings, series)
    except (IndexError, dicom.DicomDecodeError) as exc:
        raise ApiError(404, "thumbnail_unavailable", "No thumbnail for this series") from exc
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": FRAME_CACHE_CONTROL})


@router.get(
    "/series/{series_id}/frames/{index}",
    response_class=Response,
    responses={200: {"content": OCTET, "description": "float32 little-endian, row-major; dims in X-* headers"}},
)
def series_frame(series_id: str, index: int, user: CurrentUser, session: SessionDep, settings: SettingsDep):
    """One frame as float32 values after the modality LUT. Headers: ``X-Width``, ``X-Height``,
    ``X-Spacing-X/Y`` (mm), ``X-Center``/``X-Window``/``X-VOI`` (default window), ``X-Inverted``,
    ``X-Plane``, ``X-Left/Right/Top/Bottom`` (orientation letters), ``X-Index``, ``X-Count``,
    ``X-Instance-Number``, ``X-Sop-Uid``, ``X-Frame``. Color frames: 422 ``frame_is_color`` (use ``/image``)."""
    series = _get_series(session, user, series_id)
    try:
        values, meta, instance, frame = render.load_frame(session, settings, series, index)
    except (IndexError, dicom.DicomDecodeError) as exc:
        raise _frame_error(exc) from exc
    if meta.color:
        raise ApiError(422, "frame_is_color", "Color frames are served as images: /frames/{index}/image")
    headers = {
        **meta.headers(),
        "X-Index": str(index),
        "X-Count": str(series.frame_count),
        "X-Instance-Number": "" if instance.instance_number is None else str(instance.instance_number),
        "X-Sop-Uid": instance.sop_uid,
        "X-Frame": str(frame),
        "Cache-Control": FRAME_CACHE_CONTROL,
    }
    return Response(content=values.tobytes(), media_type="application/octet-stream", headers=headers)


@router.get(
    "/series/{series_id}/frames/{index}/image",
    response_class=Response,
    responses={200: {"content": IMAGE, "description": "8-bit image at the native matrix; dims in X-* headers"}},
)
def series_frame_image(
    series_id: str,
    index: int,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    image_format: Literal["png", "webp"] = Query("png", alias="format"),
):
    """One frame as an 8-bit image at its native matrix (not resized - the viewer scales by ``X-Spacing-X/Y``).
    Color frames in true color: YBR is converted to RGB and palettes are applied on the server. Grayscale frames in
    their default window. ``format=webp`` gives lossless WebP when the server supports it (else PNG; see the
    content type). Headers as ``/frames/{index}`` plus ``X-Color`` (``1``/``0``); ``X-Photometric`` and no window
    headers for color frames."""
    series = _get_series(session, user, series_id)
    try:
        data, media_type, meta, instance, frame = render.frame_image(session, settings, series, index, image_format)
    except (IndexError, dicom.DicomDecodeError) as exc:
        raise _frame_error(exc) from exc
    headers = {
        **meta.headers(),
        "X-Color": "1" if meta.color else "0",
        "X-Index": str(index),
        "X-Count": str(series.frame_count),
        "X-Instance-Number": "" if instance.instance_number is None else str(instance.instance_number),
        "X-Sop-Uid": instance.sop_uid,
        "X-Frame": str(frame),
        "Cache-Control": FRAME_CACHE_CONTROL,
    }
    return Response(content=data, media_type=media_type, headers=headers)


@router.get(
    "/series/{series_id}/frames/{index}/preview",
    response_class=Response,
    responses={200: {"content": PNG}},
)
def series_frame_preview(
    series_id: str,
    index: int,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    center: float | None = None,
    width: float | None = Query(None, gt=0),
    max_side: int = Query(1024, ge=32, le=2048),
):
    """PNG of one frame, windowed (default window unless ``center``/``width`` given), physical aspect. Color frames
    in true color (``center``/``width`` are ignored)."""
    series = _get_series(session, user, series_id)
    window = (center, width) if center is not None and width is not None else None
    try:
        png, _meta, _instance, _frame = render.preview_png(session, settings, series, index, window, max_side)
    except (IndexError, dicom.DicomDecodeError) as exc:
        raise _frame_error(exc) from exc
    return Response(content=png, media_type="image/png", headers={"Cache-Control": FRAME_CACHE_CONTROL})


# --- uploads / import -----------------------------------------------------------------------------
def _upload_error(exc: UploadError) -> ApiError:
    return bad_request(exc.code, str(exc))


def _session_for(session: Session, user: User, settings: SettingsDep, upload_id: str) -> UploadSession:
    upload = load_session(settings, upload_id)
    if upload is None or upload.user_id != user.id:
        raise not_found("upload")
    require_person_access(session, user, upload.person_id, write=True)
    return upload


def _upload_read(upload: UploadSession) -> UploadSessionRead:
    count, size = upload.stats()
    return UploadSessionRead(
        id=upload.id, person_id=upload.person_id, file_count=count, size_bytes=size, max_request_bytes=MAX_REQUEST_BYTES
    )


@router.post("/uploads", response_model=UploadSessionRead, status_code=status.HTTP_201_CREATED)
def create_upload(body: UploadSessionCreate, user: CurrentUser, session: SessionDep, settings: SettingsDep):
    """Start a chunked upload (folder of a CD, many files, or a large ZIP). Then send files, then commit."""
    require_person_access(session, user, body.person_id, write=True)
    return _upload_read(create_session(settings, body.person_id, user.id))


async def _save_upload_files(upload: UploadSession, files: list[UploadFile], paths: list[str]) -> int:
    count, size = upload.stats()
    if count + len(files) > MAX_FILES_PER_SESSION:
        raise UploadError("upload_too_many_files", "Too many files in this upload")
    received = 0
    for position, item in enumerate(files):
        name = paths[position] if position < len(paths) and paths[position] else (item.filename or "")
        dest = upload.target(name or f"file-{position}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("wb") as out:
            while chunk := await item.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_SESSION_BYTES:
                    raise UploadError("upload_too_large", "Upload exceeds the size limit")
                out.write(chunk)
        received += 1
    return received


@router.post("/uploads/{upload_id}/files", response_model=UploadFilesResult)
async def upload_files(
    upload_id: str,
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    files: Annotated[list[UploadFile], File(description="DICOM files, ZIPs; filename = relative path")],
    paths: Annotated[list[str] | None, Form(description="relative paths, same order as files")] = None,
) -> UploadFilesResult:
    """Add a batch of files (multipart). Relative paths come from ``paths`` or the file names."""
    upload = _session_for(session, user, settings, upload_id)
    try:
        received = await _save_upload_files(upload, files, paths or [])
    except UploadError as exc:
        raise _upload_error(exc) from exc
    count, size = upload.stats()
    return UploadFilesResult(file_count=count, size_bytes=size, received=received)


@router.put("/uploads/{upload_id}/chunk", response_model=UploadFilesResult)
async def upload_chunk(
    upload_id: str,
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    path: str = Query(min_length=1, max_length=2000),
    offset: int = Query(0, ge=0),
) -> UploadFilesResult:
    """Append raw bytes (``application/octet-stream``) to one file at ``offset`` - for files larger than
    ``maxRequestBytes`` (e.g. a ZIP of a whole CD). ``offset`` must equal the current size (409 otherwise)."""
    upload = _session_for(session, user, settings, upload_id)
    try:
        dest = upload.target(path)
    except UploadError as exc:
        raise _upload_error(exc) from exc
    current = dest.stat().st_size if dest.exists() else 0
    if offset != current:
        raise conflict("offset_mismatch", "Chunk offset does not match the stored size", size=current)
    _count, total = upload.stats()
    dest.parent.mkdir(parents=True, exist_ok=True)
    received = 0
    with dest.open("ab" if offset else "wb") as out:
        async for chunk in request.stream():
            received += len(chunk)
            if received > MAX_REQUEST_BYTES + 1024 * 1024 or total + received > MAX_SESSION_BYTES:
                raise ApiError(413, "payload_too_large", "Chunk too large")
            out.write(chunk)
    count, size = upload.stats()
    return UploadFilesResult(file_count=count, size_bytes=size, received=received)


def _start_import(session: Session, upload: UploadSession) -> ImportStarted:
    count, _size = upload.stats()
    if count == 0:
        raise bad_request("upload_empty", "No files were uploaded")
    job = enqueue(
        session,
        IMPORT_JOB,
        {"upload_id": upload.id, "phase": "queued"},
        target=("imaging_upload", upload.id),
        person_id=upload.person_id,
        max_attempts=2,
    )
    job.result = {"phase": "queued", "total": count, "processed": 0}
    session.commit()
    mark_committed(upload)
    return ImportStarted(job_id=job.id, upload_id=upload.id)


@router.post("/uploads/{upload_id}/commit", response_model=ImportStarted, status_code=status.HTTP_202_ACCEPTED)
def commit_upload(upload_id: str, user: CurrentUser, session: SessionDep, settings: SettingsDep) -> ImportStarted:
    """Start the import job. Progress: ``GET /api/v1/jobs/{jobId}`` (``result`` = ImportProgress)."""
    return _start_import(session, _session_for(session, user, settings, upload_id))


@router.delete("/uploads/{upload_id}", status_code=status.HTTP_204_NO_CONTENT)
def abort_upload(upload_id: str, user: CurrentUser, session: SessionDep, settings: SettingsDep) -> None:
    drop_session(_session_for(session, user, settings, upload_id))


@router.post("/imports", response_model=ImportStarted, status_code=status.HTTP_202_ACCEPTED)
async def import_files(
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    person_id: Annotated[str, Form()],
    files: Annotated[list[UploadFile], File(description="ZIP archive(s) or DICOM files")],
    paths: Annotated[list[str] | None, Form()] = None,
) -> ImportStarted:
    """One-shot import of a ZIP or a few files (request ≤ GA_MAX_BODY_MB). Larger sets: ``/uploads``."""
    require_person_access(session, user, person_id, write=True)
    upload = create_session(settings, person_id, user.id)
    try:
        await _save_upload_files(upload, files, paths or [])
    except UploadError as exc:
        shutil.rmtree(upload.root, ignore_errors=True)
        raise _upload_error(exc) from exc
    return _start_import(session, upload)


# --- AI source basket -----------------------------------------------------------------------------
@router.post("/ai/preview", response_model=AiPreviewRead, status_code=status.HTTP_201_CREATED)
def ai_preview(
    body: ImagingAiPreviewRequest, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> AiPreviewRead:
    """Egress preview (shared ``ai_egress``): renders the selected slices and stores the exact outgoing package.

    409 ``ai_off`` without a vision-capable provider, 403 ``local_only`` for a blocked cloud provider. The browser
    shows the result in the shared ``EgressPreviewDialog`` and confirms it via ``/ai/ask``."""
    require_person_access(session, user, body.person_id)
    study = _get_study(session, user, body.study_id)
    if study.person_id != body.person_id:
        raise bad_request("study_person_mismatch", "Study belongs to another person")
    provider = ai.vision_provider(session, study.person_id)
    try:
        request = ai.build_request(
            session,
            settings,
            study=study,
            frames=body.frames,
            question=body.question,
            include_notes=body.include_notes,
            lang=_lang(session, user),
            points=body.points,
        )
    except ValueError as exc:
        raise bad_request(str(exc), "Invalid image selection") from exc
    except (IndexError, dicom.DicomDecodeError) as exc:
        raise _frame_error(exc) from exc
    context: dict[str, object] = {"study_id": study.id}
    if body.points:  # image [Bn] -> slice, for mapping the AI's points back in /ai/ask
        context |= {"points": True, "frames": ai.frame_anchors(session, study, body.frames)}
    try:
        row = egress.create_preview(
            session,
            provider=provider,
            request=request,
            purpose=ai.PURPOSE,
            person_id=study.person_id,
            user_id=user.id,
            context=context,
        )
    except ProviderError as exc:
        raise bad_request(f"ai_{exc.code}", exc.message) from exc
    session.commit()
    return egress.preview_read(session, row)


@router.post("/ai/ask", response_model=ImagingAiAnswer)
def ai_ask(
    body: ImagingAiAskRequest, request: Request, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> ImagingAiAnswer:
    """Send exactly the confirmed package (hash-checked, one-shot) and return the guarded answer, signed so that
    exactly this text can be saved as a comment of kind ``ai``. A preview with ``points: true`` also returns the
    checked image points (each signed); an unreadable structure falls back to the text answer with a ``warning``.

    409 ``preview_stale`` (expired, used, other user or hash mismatch), 403 ``local_only``, 502 ``ai_provider_error``.
    """
    row = session.get(AiEgress, body.preview_id)
    if row is None or row.purpose != ai.PURPOSE:
        raise not_found("preview")
    if row.subject_person_id:
        require_person_access(session, user, row.subject_person_id)
    context = dict(row.context_json or {})
    study_id = context.get("study_id")
    study = _get_study(session, user, study_id if isinstance(study_id, str) else "")
    want_points = context.get("points") is True
    raw_frames = context.get("frames")
    frames = [f for f in raw_frames if isinstance(f, dict)] if isinstance(raw_frames, list) else []
    row = egress.confirm(
        session,
        preview_id=row.id,
        sha256=body.sha256,
        user_id=user.id,
        purpose=ai.PURPOSE,
        person_id=row.subject_person_id,
        context={"study_id": study.id},
    )
    lang = _lang(session, user)
    result: AiChatResult | AiExtractResult | None
    try:
        result = run_async(egress.send(session, row))
    except ProviderError as exc:
        session.commit()
        if not (want_points and exc.code == "invalid_json" and (exc.raw_text or "").strip()):
            raise provider_error(exc) from exc
        result = None  # the model answered in prose instead of JSON: keep the prose, without points
        raw_text = exc.raw_text or ""
    else:
        session.commit()
        raw_text = result.text if isinstance(result, AiChatResult) else (result.raw_text or "")
    reply: ai.PointReply | None = None
    if want_points:
        data = result.data if isinstance(result, AiExtractResult) else None
        reply = ai.read_points(data, raw_text, frames, lang, settings.catalog_dir)
        raw_text = reply.answer
    text, replaced = ai.guard(raw_text.strip(), lang, settings.catalog_dir)
    config = session.get(AiProviderConfig, row.provider_id) if row.provider_id else None
    provider_name = config.name if config else row.provider_kind
    model = result.model if result is not None else row.model
    ai_model = ai.ai_model_label(provider_name, model)
    secret: bytes = request.app.state.secret
    points = [
        ImagingAiPoint(
            series_id=p.series_id,
            index=p.index,
            sop_uid=p.sop_uid,
            frame=p.frame,
            x=p.x,
            y=p.y,
            title=p.title,
            text=p.text,
            signature=ai.signature(secret, user.id, study.id, ai_model, p.text),
        )
        for p in (reply.points if reply else [])
    ]
    warning = None
    if reply is not None and not reply.readable:
        warning = ai.t("ai.points_unreadable", lang)
    elif reply is not None and reply.dropped:
        warning = ai.t("ai.points_dropped", lang, count=reply.dropped)
    return ImagingAiAnswer(
        text=text,
        model=model,
        provider=provider_name,
        replaced=replaced,
        study_id=study.id,
        ai_model=ai_model,
        signature=ai.signature(secret, user.id, study.id, ai_model, text),
        points=points,
        warning=warning,
    )


router.include_router(review_router)
