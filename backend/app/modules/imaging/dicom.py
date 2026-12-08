"""DICOM reading, frame decoding and presentation - ported from DICOM-Viewer ``imaging.py``.

* :func:`read_header` / :func:`parse_header` read the metadata the index needs (no pixel data).
* :func:`decode_frame` returns one frame plus display metadata (spacing, orientation letters, ...):
  grayscale objects as float32 (modality LUT = rescale slope/intercept applied, default window, VOI function,
  inversion), color objects (RGB, YBR_*, PALETTE COLOR) as 8-bit RGB (``FrameMeta.color``) - YBR is converted
  by pydicom while decoding, palettes through :func:`pydicom.pixels.apply_color_lut`.
* :func:`apply_voi` / :func:`display_image` implement the DICOM VOI functions LINEAR, LINEAR_EXACT and SIGMOID
  (PS3.3 C.11.2.1.2) for server-side PNG previews (thumbnails, AI source basket). The browser uses the same
  formulas (``frontend/src/modules/imaging/windowing.ts``). Color frames are never windowed.

Compressed transfer syntaxes (JPEG incl. baseline YBR_FULL_422, JPEG-LS, JPEG 2000, RLE) decode through
pydicom + pylibjpeg (Pillow as second JPEG/JPEG 2000 decoder).
"""

from __future__ import annotations

import io
import math
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pydicom
from PIL import Image, features
from pydicom.dataset import Dataset
from pydicom.errors import InvalidDicomError
from pydicom.pixels.processing import apply_color_lut, apply_modality_lut
from pydicom.pixels.utils import pixel_array

DICOMDIR_SOP_CLASS = "1.2.840.10008.1.3.10"
DICOM_SUFFIXES = frozenset({"", ".ima", ".dcm", ".dicom", ".dic"})
VOI_FUNCTIONS = ("LINEAR", "LINEAR_EXACT", "SIGMOID")
GRAYSCALE_PHOTOMETRICS = frozenset({"MONOCHROME1", "MONOCHROME2"})
# Shown in true color (converted to RGB on the server). YBR_ICT/YBR_RCT only occur with JPEG 2000, whose decoders
# return RGB. Not supported: YBR_PARTIAL_420/422 (MPEG video, retired), HSV/ARGB/CMYK (retired).
COLOR_PHOTOMETRICS = frozenset({"RGB", "YBR_FULL", "YBR_FULL_422", "YBR_ICT", "YBR_RCT", "PALETTE COLOR"})
Plane = Literal["axial", "sagittal", "coronal", ""]


class DicomDecodeError(ValueError):
    """The frame cannot be shown as an image (no values in the message)."""


def is_color(photometric: str, samples: int) -> bool:
    """A supported color photometric interpretation with the matching samples per pixel."""
    if photometric not in COLOR_PHOTOMETRICS:
        return False
    return samples == (1 if photometric == "PALETTE COLOR" else 3)


# --- small helpers (DICOM-Viewer) ---------------------------------------------------------------
def vector(value: Any, length: int) -> np.ndarray | None:
    try:
        if value is not None and len(value) == length:
            result = np.asarray([float(v) for v in value], dtype=float)
            if np.isfinite(result).all():
                return result
    except (TypeError, ValueError):
        return None
    return None


def first_number(value: Any) -> float | None:
    if value is None:
        return None
    if not isinstance(value, str | bytes) and hasattr(value, "__len__"):
        value = value[0] if len(value) else None
    try:
        number = float(value) if value is not None else None
    except (TypeError, ValueError):
        return None
    return number if number is not None and math.isfinite(number) else None


def numbers(value: Any) -> list[float]:
    if value is None:
        return []
    items = value if not isinstance(value, str | bytes) and hasattr(value, "__len__") else [value]
    out: list[float] = []
    for item in items:
        number = first_number(item)
        if number is not None:
            out.append(number)
    return out


def text(value: Any, limit: int = 200) -> str:
    if value is None:
        return ""
    return str(value).strip()[:limit]


def voi_function(value: Any) -> str:
    name = str(value or "LINEAR").strip().upper()
    return name if name in VOI_FUNCTIONS else "LINEAR"


def window_of(ds: Any) -> tuple[float, float, str] | None:
    center = first_number(ds.get("WindowCenter"))
    width = first_number(ds.get("WindowWidth"))
    if center is not None and width is not None and width > 0:
        return center, width, voi_function(ds.get("VOILUTFunction"))
    return None


def windows_of(ds: Any) -> list[dict[str, Any]]:
    """All window presets stored in the header (WindowCenter/Width may be multi-valued)."""
    centers, widths = numbers(ds.get("WindowCenter")), numbers(ds.get("WindowWidth"))
    raw = ds.get("WindowCenterWidthExplanation")
    if raw is None:
        explanations: list[str] = []
    elif isinstance(raw, str | bytes):
        explanations = [str(raw)]
    else:
        explanations = [str(item) for item in raw]
    function = voi_function(ds.get("VOILUTFunction"))
    out = []
    for index, (center, width) in enumerate(zip(centers, widths, strict=False)):
        if width > 0:
            label = text(explanations[index], 64) if index < len(explanations) else ""
            out.append({"center": center, "width": width, "function": function, "explanation": label})
    return out[:8]


def shared_or_frame(ds: Any, frame: int, sequence: str) -> Any:
    """Resolve enhanced multi-frame functional groups before top-level tags (DICOM-Viewer)."""
    for group, index in (("PerFrameFunctionalGroupsSequence", frame), ("SharedFunctionalGroupsSequence", 0)):
        groups = ds.get(group, ())
        if len(groups) > index:
            values = groups[index].get(sequence, ())
            if values:
                return values[0]
    return ds


def plane(axes: np.ndarray | None) -> Plane:
    if axes is None:
        return ""
    normal = np.cross(axes[:3], axes[3:])
    if not np.isfinite(normal).all() or not normal.any():
        return ""
    return ("sagittal", "coronal", "axial")[int(np.argmax(np.abs(normal)))]  # type: ignore[return-value]


def direction(axis: np.ndarray) -> str:
    # Positive LPS coordinates point to the patient's left, posterior, superior.
    return "".join(("LPS" if axis[i] > 0 else "RAI")[i] for i in np.argsort(-np.abs(axis)) if abs(axis[i]) >= 0.2)


def dicom_date(value: Any) -> date | None:
    raw = text(value, 16).replace("-", "").replace(".", "")
    if len(raw) >= 8 and raw[:8].isdigit():
        try:
            return date(int(raw[:4]), int(raw[4:6]), int(raw[6:8]))
        except ValueError:
            return None
    return None


def int_or_none(value: Any) -> int | None:
    number = first_number(value)
    return int(number) if number is not None else None


# --- header -------------------------------------------------------------------------------------
def looks_like_dicom(path: Path) -> bool:
    """Part 10 preamble (``DICM`` at byte 128) or a typical CD file name (no/IMA/DCM suffix)."""
    try:
        with path.open("rb") as handle:
            head = handle.read(132)
    except OSError:
        return False
    if len(head) == 132 and head[128:132] == b"DICM":
        return True
    return path.suffix.lower() in DICOM_SUFFIXES and path.name.upper() != "DICOMDIR" and len(head) >= 8


def read_header(path: Path) -> Dataset | None:
    """Header without pixel data, ``None`` if the file is not a usable DICOM object."""
    try:
        ds = pydicom.dcmread(path, stop_before_pixels=True, force=True)
    except (InvalidDicomError, OSError, ValueError, TypeError, AttributeError, KeyError, IndexError, EOFError):
        return None
    except Exception:  # pydicom raises assorted errors on garbage; never crash an import
        return None
    if not ds.get("SOPInstanceUID") or not ds.get("StudyInstanceUID"):
        return None
    return ds


@dataclass
class PresentationWindow:
    sop_uid: str
    frame: int | None  # 0-based, None = all frames
    center: float
    width: float
    function: str


@dataclass
class InstanceHeader:
    kind: Literal["image", "presentation", "other"]
    reason: str  # skip reason for kind == "other"
    study_uid: str
    series_uid: str
    sop_uid: str
    sop_class_uid: str = ""
    study_date: date | None = None
    study_time: str = ""
    study_description: str = ""
    accession_number: str = ""
    institution: str = ""
    series_number: int | None = None
    series_description: str = ""
    modality: str = ""
    body_part: str = ""
    instance_number: int | None = None
    frame_count: int = 1
    rows: int | None = None
    columns: int | None = None
    photometric: str = ""
    color: bool = False  # RGB / YBR_* / PALETTE COLOR, shown in true color (no windowing)
    orientation: list[float] | None = None
    position: list[float] | None = None
    distance: float | None = None
    plane: str = ""
    pixel_spacing: list[float] | None = None
    slice_thickness: float | None = None
    window_center: float | None = None
    window_width: float | None = None
    voi_function: str | None = None
    windows: list[dict[str, Any]] = field(default_factory=list)
    rescale_slope: float | None = None
    rescale_intercept: float | None = None
    transfer_syntax: str = ""
    compressed: bool = False
    presentation_windows: list[PresentationWindow] = field(default_factory=list)
    presentation_created: str = ""


def _presentation_windows(ds: Dataset) -> list[PresentationWindow]:
    out: list[PresentationWindow] = []
    for item in ds.get("SoftcopyVOILUTSequence", ()):
        spec = window_of(item)
        if not spec:
            continue
        for ref in item.get("ReferencedImageSequence", ()):
            sop = text(ref.get("ReferencedSOPInstanceUID"), 64)
            if not sop:
                continue
            raw = ref.get("ReferencedFrameNumber")
            if raw is None:
                frames: list[int | None] = [None]
            elif not isinstance(raw, str | bytes) and hasattr(raw, "__iter__"):
                frames = [int(n) - 1 for n in raw]
            else:
                frames = [int(raw) - 1]
            for frame in frames:
                out.append(PresentationWindow(sop, frame, spec[0], spec[1], spec[2]))
    return out


def parse_header(ds: Dataset) -> InstanceHeader:
    meta = getattr(ds, "file_meta", None)
    sop_class = text(ds.get("SOPClassUID") or (meta.get("MediaStorageSOPClassUID") if meta else ""), 64)
    syntax = meta.get("TransferSyntaxUID") if meta is not None else None
    header = InstanceHeader(
        kind="other",
        reason="",
        study_uid=text(ds.get("StudyInstanceUID"), 64),
        series_uid=text(ds.get("SeriesInstanceUID"), 64),
        sop_uid=text(ds.get("SOPInstanceUID"), 64),
        sop_class_uid=sop_class,
        study_date=dicom_date(ds.get("StudyDate")),
        study_time=text(ds.get("StudyTime"), 16),
        study_description=text(ds.get("StudyDescription")),
        accession_number=text(ds.get("AccessionNumber"), 32),
        institution=text(ds.get("InstitutionName")),
        series_number=int_or_none(ds.get("SeriesNumber")),
        series_description=text(ds.get("SeriesDescription")),
        modality=text(ds.get("Modality"), 16).upper(),
        body_part=text(ds.get("BodyPartExamined"), 64),
        instance_number=int_or_none(ds.get("InstanceNumber")),
        transfer_syntax=str(syntax.name) if syntax is not None else "",
        compressed=bool(syntax is not None and syntax.is_compressed),
    )
    if sop_class == DICOMDIR_SOP_CLASS:
        header.reason = "dicomdir"
        return header
    if header.modality == "PR" or (ds.get("SoftcopyVOILUTSequence") is not None and not ds.get("Rows")):
        header.kind = "presentation"
        header.presentation_windows = _presentation_windows(ds)
        header.presentation_created = text(ds.get("PresentationCreationDate"), 8) + text(
            ds.get("PresentationCreationTime"), 16
        )
        return header
    rows, columns = int_or_none(ds.get("Rows")), int_or_none(ds.get("Columns"))
    photometric = text(ds.get("PhotometricInterpretation"), 16).upper()
    samples = int_or_none(ds.get("SamplesPerPixel")) or 1
    if not rows or not columns:
        header.reason = "no_pixels"
        return header
    color = is_color(photometric, samples)
    if not color and (photometric not in GRAYSCALE_PHOTOMETRICS or samples != 1):
        header.reason = "unsupported_photometric"
        return header
    count = int_or_none(ds.get("NumberOfFrames")) or 1
    if count < 1:
        header.reason = "no_frames"
        return header
    geometry = shared_or_frame(ds, 0, "PlaneOrientationSequence")
    axes = vector(geometry.get("ImageOrientationPatient"), 6)
    position_source = shared_or_frame(ds, 0, "PlanePositionSequence")
    pos = vector(position_source.get("ImagePositionPatient"), 3)
    measures = shared_or_frame(ds, 0, "PixelMeasuresSequence")
    spacing = vector(measures.get("PixelSpacing"), 2)
    voi = window_of(shared_or_frame(ds, 0, "FrameVOILUTSequence"))
    transform = shared_or_frame(ds, 0, "PixelValueTransformationSequence")
    header.kind = "image"
    header.rows, header.columns, header.photometric, header.frame_count = rows, columns, photometric, count
    header.color = color
    header.orientation = [round(float(v), 6) for v in axes] if axes is not None else None
    header.position = [round(float(v), 4) for v in pos] if pos is not None else None
    if pos is not None and axes is not None:
        header.distance = round(float(np.dot(pos, np.cross(axes[:3], axes[3:]))), 4)
    header.plane = plane(axes)
    header.pixel_spacing = [float(v) for v in spacing] if spacing is not None and min(spacing) > 0 else None
    header.slice_thickness = first_number(measures.get("SliceThickness", ds.get("SliceThickness")))
    if color:  # modality and VOI LUTs (PS3.3 C.11.1/C.11.2) apply to grayscale pixels only
        return header
    if voi:
        header.window_center, header.window_width, header.voi_function = voi
    header.windows = windows_of(shared_or_frame(ds, 0, "FrameVOILUTSequence"))
    header.rescale_slope = first_number(transform.get("RescaleSlope"))
    header.rescale_intercept = first_number(transform.get("RescaleIntercept"))
    return header


# --- decoding -----------------------------------------------------------------------------------
@dataclass
class FrameMeta:
    width: int
    height: int
    center: float
    window: float
    voi: str
    inverted: bool
    plane: str
    left: str
    right: str
    top: str
    bottom: str
    spacing_x: float
    spacing_y: float
    window_source: Literal["dicom", "presentation", "auto", "none"]
    color: bool = False  # values are 8-bit RGB (rows, columns, 3); the window fields are unused
    photometric: str = ""  # as stored in the file (e.g. YBR_FULL_422); color values are RGB nevertheless

    def headers(self) -> dict[str, str]:
        if self.color:  # no window: color frames are shown as they are
            return {
                "X-Width": str(self.width),
                "X-Height": str(self.height),
                "X-Plane": self.plane,
                "X-Left": self.left,
                "X-Right": self.right,
                "X-Top": self.top,
                "X-Bottom": self.bottom,
                "X-Spacing-X": repr(float(self.spacing_x)),
                "X-Spacing-Y": repr(float(self.spacing_y)),
                "X-Color": "1",
                "X-Photometric": self.photometric,
            }
        return {
            "X-Width": str(self.width),
            "X-Height": str(self.height),
            "X-Center": repr(float(self.center)),
            "X-Window": repr(float(self.window)),
            "X-VOI": self.voi,
            "X-Inverted": "1" if self.inverted else "0",
            "X-Plane": self.plane,
            "X-Left": self.left,
            "X-Right": self.right,
            "X-Top": self.top,
            "X-Bottom": self.bottom,
            "X-Spacing-X": repr(float(self.spacing_x)),
            "X-Spacing-Y": repr(float(self.spacing_y)),
            "X-Window-Source": self.window_source,
        }


class _LruCache:
    """Tiny thread-safe LRU for decoded frames (DICOM-Viewer used ``lru_cache(12)``)."""

    def __init__(self, size: int) -> None:
        self.size = size
        self.items: OrderedDict[tuple[Any, ...], tuple[np.ndarray, FrameMeta]] = OrderedDict()
        self.lock = threading.Lock()

    def get(self, key: tuple[Any, ...]) -> tuple[np.ndarray, FrameMeta] | None:
        with self.lock:
            value = self.items.get(key)
            if value is not None:
                self.items.move_to_end(key)
            return value

    def put(self, key: tuple[Any, ...], value: tuple[np.ndarray, FrameMeta]) -> None:
        with self.lock:
            self.items[key] = value
            self.items.move_to_end(key)
            while len(self.items) > self.size:
                self.items.popitem(last=False)

    def clear(self) -> None:
        with self.lock:
            self.items.clear()


FRAME_CACHE = _LruCache(24)


def auto_window(values: np.ndarray) -> tuple[float, float]:
    finite = values[np.isfinite(values)]
    if not finite.size:
        return 0.5, 1.0
    low, high = (float(v) for v in np.percentile(finite, [0.5, 99.5]))
    if high <= low:
        low, high = float(finite.min()), float(finite.max())
    return (high + low) / 2, max(high - low, 1e-6)


def rgb8(ds: Dataset, pixels: np.ndarray, photometric: str) -> np.ndarray:
    """Decoded color pixels -> contiguous 8-bit RGB ``(rows, columns, 3)``.

    pydicom already returns YBR_FULL/YBR_FULL_422 (native and JPEG) as RGB (``as_rgb`` default); palette indices go
    through the Palette Color LUT (8- or 16-bit entries); RGB with more than 8 stored bits is shifted down."""
    if photometric == "PALETTE COLOR":
        if pixels.ndim != 2:
            raise DicomDecodeError("palette frame has an unexpected shape")
        try:
            pixels = apply_color_lut(pixels, ds)
        except Exception as exc:  # broken or missing lookup table
            raise DicomDecodeError("palette lookup failed") from exc
        if pixels.dtype != np.uint8:  # 16-bit LUT entries
            pixels = np.rint(pixels.astype(np.float64) / 257.0)
    elif pixels.dtype != np.uint8:
        stored = int_or_none(ds.get("BitsStored")) or pixels.dtype.itemsize * 8
        pixels = pixels.astype(np.int64) >> max(stored - 8, 0)
    if pixels.ndim != 3 or pixels.shape[2] != 3:
        raise DicomDecodeError("frame is not an RGB image")
    return np.ascontiguousarray(np.clip(pixels, 0, 255).astype(np.uint8))


def _decode(path: Path, frame: int) -> tuple[np.ndarray, FrameMeta]:
    try:
        ds = pydicom.dcmread(path, force=True)
        pixels = pixel_array(ds, index=frame)
    except Exception as exc:  # decoder errors vary by plugin; never leak details
        raise DicomDecodeError("frame could not be decoded") from exc
    photometric = text(ds.get("PhotometricInterpretation"), 16).upper()
    color = is_color(photometric, int_or_none(ds.get("SamplesPerPixel")) or 1)
    if color:
        values = rgb8(ds, pixels, photometric)
    elif pixels.ndim != 2:
        raise DicomDecodeError("frame is not a grayscale image")
    else:
        transform = shared_or_frame(ds, frame, "PixelValueTransformationSequence")
        values = np.ascontiguousarray(apply_modality_lut(pixels, transform), dtype="<f4")
    orientation = shared_or_frame(ds, frame, "PlaneOrientationSequence")
    axes = vector(orientation.get("ImageOrientationPatient"), 6)
    directions = (
        ["", "", "", ""]
        if axes is None
        else [direction(-axes[:3]), direction(axes[:3]), direction(-axes[3:]), direction(axes[3:])]
    )
    measures = shared_or_frame(ds, frame, "PixelMeasuresSequence")
    spacing = vector(measures.get("PixelSpacing", ds.get("PixelAspectRatio")), 2)
    if spacing is None or min(spacing) <= 0:
        spacing = np.asarray([1.0, 1.0])
    spec = None if color else window_of(shared_or_frame(ds, frame, "FrameVOILUTSequence"))
    source: Literal["dicom", "presentation", "auto", "none"] = "dicom"
    if color:
        spec, source = (127.5, 256.0, "LINEAR_EXACT"), "none"
    elif spec is None:
        center, width = auto_window(values)
        spec, source = (center, width, "LINEAR_EXACT"), "auto"
    meta = FrameMeta(
        width=int(values.shape[1]),
        height=int(values.shape[0]),
        center=float(spec[0]),
        window=float(spec[1]),
        voi=spec[2],
        inverted=str(ds.get("PhotometricInterpretation", "")).upper() == "MONOCHROME1",
        plane=plane(axes),
        left=directions[0],
        right=directions[1],
        top=directions[2],
        bottom=directions[3],
        spacing_x=float(spacing[1]),
        spacing_y=float(spacing[0]),
        window_source=source,
        color=color,
        photometric=photometric,
    )
    values.setflags(write=False)
    return values, meta


def decode_frame(
    path: Path, frame: int, presentation: tuple[float, float, str] | None = None
) -> tuple[np.ndarray, FrameMeta]:
    """Decode ``frame`` (0-based) of the file at ``path``. A presentation-state window overrides the header."""
    try:
        stamp = path.stat().st_mtime_ns
    except OSError as exc:
        raise DicomDecodeError("file missing") from exc
    key = (str(path), frame, stamp)
    cached = FRAME_CACHE.get(key)
    if cached is None:
        cached = _decode(path, frame)
        FRAME_CACHE.put(key, cached)
    values, meta = cached
    if presentation is not None and not meta.color:
        meta = FrameMeta(**{**meta.__dict__, "center": presentation[0], "window": presentation[1]})
        meta.voi, meta.window_source = presentation[2], "presentation"
    return values, meta


# --- presentation (VOI) ---------------------------------------------------------------------------
def apply_voi(values: np.ndarray, center: float, width: float, function: str) -> np.ndarray:
    """DICOM VOI LUT functions (PS3.3 C.11.2.1.2) to 0..1 floats."""
    values = values.astype(np.float64, copy=False)
    function = voi_function(function)
    if function == "SIGMOID":
        width = max(float(width), 1e-12)
        return 1 / (1 + np.exp(np.clip(-4 * (values - center) / width, -80, 80)))
    if function == "LINEAR" and width >= 1:
        if width == 1:
            return (values > center - 0.5).astype(np.float64)
        levels = (values - (center - 0.5)) / (width - 1) + 0.5
        return np.clip(levels, 0, 1)
    width = max(float(width), 1e-12)  # LINEAR_EXACT (and LINEAR with width < 1)
    return np.clip((values - center) / width + 0.5, 0, 1)


def to_gray(values: np.ndarray, meta: FrameMeta, window: tuple[float, float] | None = None) -> Image.Image:
    center, width = window or (meta.center, meta.window)
    gray = np.rint(apply_voi(values, center, width, meta.voi) * 255).astype("uint8")
    return Image.fromarray(255 - gray if meta.inverted else gray)


def to_image(values: np.ndarray, meta: FrameMeta, window: tuple[float, float] | None = None) -> Image.Image:
    """8-bit image at the native matrix: RGB for color frames (``window`` ignored), else windowed grayscale."""
    if meta.color:
        return Image.fromarray(np.ascontiguousarray(values, dtype=np.uint8))
    return to_gray(values, meta, window)


def display_image(
    values: np.ndarray, meta: FrameMeta, max_side: int, window: tuple[float, float] | None = None
) -> Image.Image:
    """8-bit image (windowed grayscale or true color) resized to the physical aspect ratio (pixel spacing),
    longest side ``max_side`` (never enlarged)."""
    image = to_image(values, meta, window)
    physical_w = image.width * meta.spacing_x
    physical_h = image.height * meta.spacing_y
    factor = min(max_side, max(image.size)) / max(physical_w, physical_h)
    size = (max(1, round(physical_w * factor)), max(1, round(physical_h * factor)))
    if size != image.size:
        image = image.resize(size, Image.Resampling.LANCZOS)
    return image


def png_bytes(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, "PNG", optimize=False)
    return out.getvalue()


def webp_available() -> bool:
    return bool(features.check("webp"))


def image_bytes(image: Image.Image, fmt: str = "png") -> tuple[bytes, str]:
    """``(data, media type)``: lossless WebP if asked for and Pillow has it, else PNG."""
    if fmt == "webp" and webp_available():
        out = io.BytesIO()
        image.save(out, "WEBP", lossless=True, method=1)
        return out.getvalue(), "image/webp"
    return png_bytes(image), "image/png"
