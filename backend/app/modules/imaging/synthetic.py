"""Synthetic DICOM studies for tests, demo and development - never real patient data.

A head-like MR phantom made of ellipsoids (scalp, skull, CSF, gray/white matter, ventricles, eyes) is sampled
directly in patient coordinates (LPS), so each series gets correct ImagePositionPatient /
ImageOrientationPatient. One study contains:

* series 1 ``T2 tra``     axial, LINEAR window with two presets (multi-valued WindowCenter/Width)
* series 2 ``T1 sag``     sagittal, LINEAR_EXACT window, RescaleSlope 2 / RescaleIntercept -100
* series 3 ``FLAIR cor``  coronal, SIGMOID window, JPEG 2000 lossless (pylibjpeg) - RLE as fallback
* optionally a grayscale softcopy presentation state (PR) with a window for a few axial images
* optionally color objects (:class:`ColorSpec`, :func:`default_color_series`): secondary captures like the 3D
  renderings or screenshots on patient CDs - RGB, YBR_FULL, PALETTE COLOR and JPEG baseline YBR_FULL_422, single-
  and multi-frame, with smooth synthetic color gradients (:func:`expected_color` gives the RGB the viewer must show)
* a DICOMDIR (pydicom ``FileSet``), CD-style file names without extension

CLI: ``app imaging-synthetic --out <dir>``. The fictional demo patient is "Beispiel^Jonas".
"""

from __future__ import annotations

import hashlib
import io
import logging
import zipfile
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import numpy as np
from PIL import Image
from pydicom.dataset import Dataset, FileMetaDataset
from pydicom.encaps import encapsulate
from pydicom.pixels.processing import convert_color_space
from pydicom.sequence import Sequence
from pydicom.uid import (
    PYDICOM_IMPLEMENTATION_UID,
    UID,
    ExplicitVRLittleEndian,
    JPEG2000Lossless,
    JPEGBaseline8Bit,
    RLELossless,
    generate_uid,
)

log = logging.getLogger(__name__)

MR_IMAGE_STORAGE = "1.2.840.10008.5.1.4.1.1.4"
GSPS_STORAGE = "1.2.840.10008.5.1.4.1.1.11.1"
SECONDARY_CAPTURE_STORAGE = "1.2.840.10008.5.1.4.1.1.7"
MULTIFRAME_TRUE_COLOR_SC_STORAGE = "1.2.840.10008.5.1.4.1.1.7.4"
COLOR_PHOTOMETRICS = ("RGB", "YBR_FULL", "YBR_FULL_422", "PALETTE COLOR")  # YBR_FULL_422 = JPEG baseline
# 16-entry palette with 16-bit LUT entries (8-bit colors * 257, so the 8-bit RGB the viewer shows is exact)
PALETTE = np.array(
    [
        (0, 0, 0), (40, 20, 90), (70, 40, 160), (40, 90, 200), (20, 150, 210), (30, 190, 170), (60, 210, 110),
        (130, 220, 60), (200, 220, 40), (240, 190, 40), (250, 140, 40), (240, 90, 50), (220, 50, 70),
        (200, 40, 140), (230, 140, 220), (255, 255, 255),
    ],
    dtype=np.uint16,
)  # fmt: skip
FOV_MM = 240.0
PLANES = {  # row direction (increasing column index), column direction (increasing row index), slice axis
    "axial": ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), 2),
    "sagittal": ((0.0, 1.0, 0.0), (0.0, 0.0, -1.0), 0),
    "coronal": ((1.0, 0.0, 0.0), (0.0, 0.0, -1.0), 1),
}
TISSUES = {  # real (rescaled) signal per weighting
    "t1": {"scalp": 800, "bone": 60, "csf": 180, "gm": 520, "wm": 760, "eye": 160},
    "t2": {"scalp": 500, "bone": 50, "csf": 1150, "gm": 700, "wm": 520, "eye": 1100},
    "flair": {"scalp": 600, "bone": 40, "csf": 90, "gm": 720, "wm": 560, "eye": 120},
}
# (tissue, center mm, semi-axes mm) - later entries override earlier ones
ELLIPSOIDS: list[tuple[str, tuple[float, float, float], tuple[float, float, float]]] = [
    ("scalp", (0, 0, 0), (78, 98, 88)),
    ("bone", (0, 0, 0), (73, 93, 83)),
    ("csf", (0, 0, 0), (68, 88, 78)),
    ("gm", (0, 0, 0), (65, 85, 75)),
    ("wm", (0, 0, 2), (52, 70, 58)),
    ("gm", (-22, 5, 0), (9, 11, 9)),
    ("gm", (22, 5, 0), (9, 11, 9)),
    ("gm", (0, 48, -50), (40, 24, 20)),
    ("csf", (-11, 0, 12), (7, 26, 13)),
    ("csf", (11, 0, 12), (7, 26, 13)),
    ("eye", (-30, -80, -20), (11, 11, 11)),
    ("eye", (30, -80, -20), (11, 11, 11)),
]


@dataclass
class SeriesSpec:
    number: int
    description: str
    plane: str
    weighting: str
    slices: int
    spacing: float  # slice distance in mm
    window: tuple[list[float], list[float], str, list[str]]  # centers, widths, VOI function, explanations
    slope: float = 1.0
    intercept: float = 0.0
    compressed: bool = False
    instance_numbers: bool = True


@dataclass
class ColorSpec:
    """A synthetic color series (secondary capture, like a 3D rendering or screenshot on a patient CD)."""

    number: int
    description: str
    photometric: str  # RGB | YBR_FULL | YBR_FULL_422 (JPEG baseline, lossy) | PALETTE COLOR
    instances: int = 2
    frames: int = 1  # > 1: multi-frame objects (RGB/YBR only)
    modality: str = "MR"


@dataclass
class SyntheticSeries:
    number: int
    description: str
    series_uid: str
    plane: str
    slices: int  # objects (files)
    sop_uids: list[str]
    transfer_syntax: str
    frames: int = 0  # stack positions (slices x frames per object)
    photometric: str = "MONOCHROME2"


@dataclass
class SyntheticStudy:
    path: Path
    study_uid: str
    files: list[Path]
    series: list[SyntheticSeries] = field(default_factory=list)
    presentation_uid: str | None = None
    dicomdir: bool = True


def default_series(slices: int = 16) -> list[SeriesSpec]:
    return [
        SeriesSpec(
            1,
            "T2 tra",
            "axial",
            "t2",
            slices + 4,
            5.0,
            ([600.0, 450.0], [1200.0, 700.0], "LINEAR", ["STANDARD", "KONTRAST"]),
        ),
        SeriesSpec(
            2,
            "T1 sag",
            "sagittal",
            "t1",
            slices,
            6.0,
            ([500.0], [1000.0], "LINEAR_EXACT", []),
            slope=2.0,
            intercept=-100.0,
        ),
        SeriesSpec(3, "FLAIR cor", "coronal", "flair", slices, 7.0, ([450.0], [900.0], "SIGMOID", []), compressed=True),
    ]


def default_color_series() -> list[ColorSpec]:
    """One series per supported color encoding: RGB (like the VRT renderings of a CT), multi-frame YBR_FULL,
    PALETTE COLOR and multi-frame JPEG baseline YBR_FULL_422."""
    return [
        ColorSpec(20, "VRT farbig", "RGB", instances=3),
        ColorSpec(21, "Farbe YBR mehrbildig", "YBR_FULL", instances=1, frames=3),
        ColorSpec(22, "Palette", "PALETTE COLOR", instances=2),
        ColorSpec(23, "JPEG farbig", "YBR_FULL_422", instances=1, frames=2),
    ]


def color_size(size: int) -> tuple[int, int]:
    """``(rows, columns)`` of color objects: not square (catches swapped axes), even width (JPEG 4:2:2)."""
    columns = max(16, size + size % 2)
    return max(8, columns * 3 // 4), columns


def color_gradient(number: int, index: int, frame: int, rows: int, columns: int) -> np.ndarray:
    """Smooth RGB pattern ``(rows, columns, 3)`` - red along x, green along y, blue per object/frame."""
    y, x = np.mgrid[0:rows, 0:columns]
    red = np.rint(x * 255 / max(columns - 1, 1))
    green = np.rint(y * 255 / max(rows - 1, 1))
    blue = np.full((rows, columns), (40 + 60 * index + 35 * frame + 25 * number) % 256)
    return np.stack([red, green, blue], axis=-1).astype(np.uint8)


def palette_indices(index: int, frame: int, rows: int, columns: int) -> np.ndarray:
    y, x = np.mgrid[0:rows, 0:columns]
    return ((x // 4 + y // 4 + index + frame) % len(PALETTE)).astype(np.uint8)


def expected_color(spec: ColorSpec, index: int, frame: int, rows: int, columns: int) -> np.ndarray:
    """The 8-bit RGB the viewer must show for frame ``frame`` of object ``index`` (JPEG: before compression)."""
    if spec.photometric == "PALETTE COLOR":
        return PALETTE[palette_indices(index, frame, rows, columns)].astype(np.uint8)
    return color_gradient(spec.number, index, frame, rows, columns)


def _jpeg(rgb: np.ndarray) -> bytes:
    out = io.BytesIO()
    Image.fromarray(rgb).save(out, "JPEG", quality=95, subsampling=1)  # baseline, YCbCr 4:2:2
    return out.getvalue()


def build_color_image(
    spec: ColorSpec, series_uid: str, index: int, study: dict[str, str], study_date: date, size: int
) -> tuple[Dataset, str]:
    seed = study["seed"]
    sop_uid = _uid(seed, "color-sop", spec.number, index)
    rows, columns = color_size(size)
    frames = max(1, spec.frames)
    palette = spec.photometric == "PALETTE COLOR"
    sop_class = MULTIFRAME_TRUE_COLOR_SC_STORAGE if frames > 1 and not palette else SECONDARY_CAPTURE_STORAGE
    jpeg = spec.photometric == "YBR_FULL_422"
    ds = Dataset()
    ds.file_meta = _file_meta(sop_class, sop_uid, JPEGBaseline8Bit if jpeg else ExplicitVRLittleEndian)
    _base(ds, study, study_date)
    ds.SOPClassUID = sop_class
    ds.SOPInstanceUID = sop_uid
    ds.Modality = spec.modality
    ds.ConversionType = "WSD"
    ds.ImageType = ["DERIVED", "SECONDARY", "OTHER", "VRT"]
    ds.SeriesInstanceUID = series_uid
    ds.SeriesNumber = spec.number
    ds.SeriesDescription = spec.description
    ds.InstanceNumber = index + 1
    ds.BurnedInAnnotation = "NO"
    ds.Rows = rows
    ds.Columns = columns
    ds.BitsAllocated = 8
    ds.BitsStored = 8
    ds.HighBit = 7
    ds.PixelRepresentation = 0
    if frames > 1:
        ds.NumberOfFrames = frames
    if palette:
        ds.SamplesPerPixel = 1
        ds.PhotometricInterpretation = "PALETTE COLOR"
        for channel, name in enumerate(("Red", "Green", "Blue")):
            setattr(ds, f"{name}PaletteColorLookupTableDescriptor", [len(PALETTE), 0, 16])
            setattr(ds, f"{name}PaletteColorLookupTableData", (PALETTE[:, channel] * 257).astype("<u2").tobytes())
        ds.PixelData = np.stack([palette_indices(index, f, rows, columns) for f in range(frames)]).tobytes()
        return ds, sop_uid
    ds.SamplesPerPixel = 3
    ds.PlanarConfiguration = 0
    rgb = np.stack([color_gradient(spec.number, index, f, rows, columns) for f in range(frames)])
    ds.PhotometricInterpretation = spec.photometric
    if jpeg:
        ds.PixelData = encapsulate([_jpeg(frame) for frame in rgb])
        ds["PixelData"].VR = "OB"
        ds["PixelData"].is_undefined_length = True
        ds.LossyImageCompression = "01"
        ds.LossyImageCompressionMethod = "ISO_10918_1"
    elif spec.photometric == "YBR_FULL":
        ds.PixelData = convert_color_space(rgb, "RGB", "YBR_FULL").astype(np.uint8).tobytes()
    else:
        ds.PixelData = rgb.tobytes()
    return ds, sop_uid


def phantom_signal(points: np.ndarray, weighting: str) -> np.ndarray:
    """Signal for ``points`` (N, 3) in mm (LPS)."""
    values = np.zeros(len(points), dtype=np.float64)
    table = TISSUES[weighting]
    for tissue, center, axes in ELLIPSOIDS:
        inside = (((points - np.asarray(center)) / np.asarray(axes)) ** 2).sum(axis=1) <= 1.0
        values[inside] = table[tissue]
    return values


def slice_geometry(plane: str, position: float, size: int) -> tuple[np.ndarray, list[float], list[float]]:
    """Point grid (size*size, 3), ImagePositionPatient and ImageOrientationPatient of one slice."""
    row_dir, col_dir, axis = PLANES[plane]
    row_v, col_v = np.asarray(row_dir), np.asarray(col_dir)
    pixel = FOV_MM / size
    origin = -(row_v + col_v) * FOV_MM / 2 + pixel / 2 * (row_v + col_v)
    origin[axis] = position
    rows, cols = np.mgrid[0:size, 0:size]
    points = origin + cols.reshape(-1, 1) * pixel * row_v + rows.reshape(-1, 1) * pixel * col_v
    return points, [round(float(v), 4) for v in origin], [*row_dir, *col_dir]


def _seed_int(seed: str) -> int:
    return int(hashlib.sha256(seed.encode()).hexdigest()[:8], 16)


def _uid(seed: str, *parts: object) -> str:
    return str(generate_uid(entropy_srcs=[seed, *(str(p) for p in parts)]))


def _base(ds: Dataset, study: dict[str, str], study_date: date) -> None:
    ds.SpecificCharacterSet = "ISO_IR 192"
    ds.PatientName = study["patient_name"]
    ds.PatientID = study["patient_id"]
    ds.PatientBirthDate = study["birth_date"]
    ds.PatientSex = study["sex"]
    ds.StudyInstanceUID = study["study_uid"]
    ds.StudyDate = study_date.strftime("%Y%m%d")
    ds.StudyTime = "101500"
    ds.StudyID = "1"
    ds.AccessionNumber = study["accession"]
    ds.StudyDescription = study["description"]
    ds.ReferringPhysicianName = ""
    ds.InstitutionName = "Synthetisches Institut"
    ds.Manufacturer = "Gesundheitsakte Synthetic"
    ds.ManufacturerModelName = "Phantom 1"


def _file_meta(sop_class: str, sop_uid: str, syntax: str = ExplicitVRLittleEndian) -> FileMetaDataset:
    meta = FileMetaDataset()
    meta.MediaStorageSOPClassUID = UID(sop_class)
    meta.MediaStorageSOPInstanceUID = UID(sop_uid)
    meta.TransferSyntaxUID = UID(syntax)
    meta.ImplementationClassUID = PYDICOM_IMPLEMENTATION_UID
    return meta


def build_image(
    spec: SeriesSpec,
    series_uid: str,
    index: int,
    study: dict[str, str],
    study_date: date,
    size: int,
    rng: np.random.Generator,
) -> tuple[Dataset, str]:
    seed = study["seed"]
    sop_uid = _uid(seed, "sop", spec.number, index)
    position = (index - (spec.slices - 1) / 2) * spec.spacing
    points, ipp, iop = slice_geometry(spec.plane, position, size)
    real = phantom_signal(points, spec.weighting).reshape(size, size)
    real = np.abs(real + rng.normal(0, 14, real.shape))  # Rician-like noise
    stored = np.clip(np.rint((real - spec.intercept) / spec.slope), 0, 4095).astype(np.uint16)

    ds = Dataset()
    ds.file_meta = _file_meta(MR_IMAGE_STORAGE, sop_uid)
    _base(ds, study, study_date)
    ds.SOPClassUID = MR_IMAGE_STORAGE
    ds.SOPInstanceUID = sop_uid
    ds.Modality = "MR"
    ds.SeriesInstanceUID = series_uid
    ds.SeriesNumber = spec.number
    ds.SeriesDescription = spec.description
    ds.ProtocolName = spec.description
    ds.BodyPartExamined = "HEAD"
    ds.ScanningSequence = "SE" if spec.weighting != "flair" else "IR"
    ds.SequenceVariant = "SK"
    ds.MRAcquisitionType = "2D"
    ds.MagneticFieldStrength = 1.5
    ds.RepetitionTime = {"t1": 550, "t2": 4200, "flair": 9000}[spec.weighting]
    ds.EchoTime = {"t1": 12, "t2": 95, "flair": 110}[spec.weighting]
    ds.FrameOfReferenceUID = _uid(seed, "for")
    if spec.instance_numbers:
        ds.InstanceNumber = index + 1
    ds.ImagePositionPatient = ipp
    ds.ImageOrientationPatient = iop
    ds.SliceLocation = round(position, 3)
    ds.SliceThickness = spec.spacing * 0.8
    ds.SpacingBetweenSlices = spec.spacing
    ds.PixelSpacing = [FOV_MM / size, FOV_MM / size]
    ds.SamplesPerPixel = 1
    ds.PhotometricInterpretation = "MONOCHROME2"
    ds.Rows = size
    ds.Columns = size
    ds.BitsAllocated = 16
    ds.BitsStored = 12
    ds.HighBit = 11
    ds.PixelRepresentation = 0
    centers, widths, function, explanations = spec.window
    ds.WindowCenter = centers if len(centers) > 1 else centers[0]
    ds.WindowWidth = widths if len(widths) > 1 else widths[0]
    if explanations:
        ds.WindowCenterWidthExplanation = explanations if len(explanations) > 1 else explanations[0]
    if function != "LINEAR":
        ds.VOILUTFunction = function
    if spec.slope != 1.0 or spec.intercept != 0.0:
        ds.RescaleSlope = spec.slope
        ds.RescaleIntercept = spec.intercept
        ds.RescaleType = "US"
    ds.PixelData = stored.astype("<u2").tobytes()
    if spec.compressed:
        try:
            ds.compress(JPEG2000Lossless, stored, encoding_plugin="pylibjpeg")
        except Exception:  # openjpeg encoder missing -> RLE (native pydicom)
            log.debug("JPEG 2000 encoder unavailable, using RLE", exc_info=True)
            ds.compress(RLELossless, stored)
    return ds, sop_uid


def build_presentation(study: dict[str, str], study_date: date, series_uid: str, sops: list[str]) -> Dataset:
    seed = study["seed"]
    sop_uid = _uid(seed, "pr")
    ds = Dataset()
    ds.file_meta = _file_meta(GSPS_STORAGE, sop_uid)
    _base(ds, study, study_date)
    ds.SOPClassUID = GSPS_STORAGE
    ds.SOPInstanceUID = sop_uid
    ds.Modality = "PR"
    ds.SeriesInstanceUID = _uid(seed, "pr-series")
    ds.SeriesNumber = 99
    ds.SeriesDescription = "Gespeicherte Ansicht"
    ds.InstanceNumber = 1
    ds.ContentLabel = "ANSICHT"
    ds.ContentDescription = "Synthetische Fensterung"
    ds.ContentCreatorName = ""
    ds.PresentationCreationDate = study_date.strftime("%Y%m%d")
    ds.PresentationCreationTime = "120000"
    referenced = Dataset()
    referenced.SeriesInstanceUID = series_uid
    images = []
    for sop in sops:
        item = Dataset()
        item.ReferencedSOPClassUID = MR_IMAGE_STORAGE
        item.ReferencedSOPInstanceUID = sop
        images.append(item)
    referenced.ReferencedImageSequence = Sequence(images)
    ds.ReferencedSeriesSequence = Sequence([referenced])
    voi = Dataset()
    voi.ReferencedImageSequence = Sequence([Dataset(item) for item in images])
    voi.WindowCenter = 520.0
    voi.WindowWidth = 640.0
    ds.SoftcopyVOILUTSequence = Sequence([voi])
    return ds


def generate_study(
    out_dir: Path,
    *,
    seed: str = "synthetic",
    study_date: date | None = None,
    size: int = 96,
    slices: int = 16,
    compressed: bool = True,
    dicomdir: bool = True,
    presentation: bool = True,
    description: str = "MRT Schädel (synthetisch)",
    patient_name: str = "Beispiel^Jonas",
    patient_id: str = "DEMO-JONAS",
    birth_date: str = "19810902",
    sex: str = "M",
    series: list[SeriesSpec] | None = None,
    color: list[ColorSpec] | None = None,
) -> SyntheticStudy:
    """Write one synthetic study into ``out_dir`` (created). Deterministic for the same ``seed``. ``color`` adds
    color objects (see :func:`default_color_series`) to the same study."""
    out_dir.mkdir(parents=True, exist_ok=True)
    study_date = study_date or date(2026, 3, 12)
    study = {
        "seed": seed,
        "study_uid": _uid(seed, "study"),
        "patient_name": patient_name,
        "patient_id": patient_id,
        "birth_date": birth_date,
        "sex": sex,
        "accession": f"SYN{_seed_int(seed) % 10_000_000:07d}",
        "description": description,
    }
    rng = np.random.default_rng(_seed_int("phantom:" + seed))
    specs = series or default_series(slices)
    datasets: list[Dataset] = []
    result = SyntheticStudy(path=out_dir, study_uid=study["study_uid"], files=[], dicomdir=dicomdir)
    for spec in specs:
        if not compressed:
            spec.compressed = False
        series_uid = _uid(seed, "series", spec.number)
        sops: list[str] = []
        syntax = ""
        for index in range(spec.slices):
            ds, sop = build_image(spec, series_uid, index, study, study_date, size, rng)
            datasets.append(ds)
            sops.append(sop)
            syntax = str(ds.file_meta.TransferSyntaxUID)
        result.series.append(
            SyntheticSeries(
                spec.number, spec.description, series_uid, spec.plane, spec.slices, sops, syntax, spec.slices
            )
        )
    for color_spec in color or []:
        series_uid = _uid(seed, "color-series", color_spec.number)
        sops, syntax = [], ""
        for index in range(color_spec.instances):
            ds, sop = build_color_image(color_spec, series_uid, index, study, study_date, size)
            datasets.append(ds)
            sops.append(sop)
            syntax = str(ds.file_meta.TransferSyntaxUID)
        result.series.append(
            SyntheticSeries(
                color_spec.number,
                color_spec.description,
                series_uid,
                "",
                color_spec.instances,
                sops,
                syntax,
                color_spec.instances * max(1, color_spec.frames),
                color_spec.photometric,
            )
        )
    if presentation and result.series:
        first = result.series[0]
        pr = build_presentation(study, study_date, first.series_uid, first.sop_uids[:3])
        result.presentation_uid = str(pr.SOPInstanceUID)
        datasets.append(pr)
    if dicomdir:
        result.files = _write_fileset(out_dir, datasets)
    else:
        for number, ds in enumerate(datasets):
            path = out_dir / f"S{int(ds.SeriesNumber):02d}" / f"IMG{number:05d}.dcm"
            path.parent.mkdir(parents=True, exist_ok=True)
            ds.save_as(path, enforce_file_format=True)
            result.files.append(path)
    return result


def _write_fileset(out_dir: Path, datasets: list[Dataset]) -> list[Path]:
    from pydicom.fileset import FileSet

    fileset = FileSet()
    fileset.ID = "SYNTHETIC"
    loose: list[Dataset] = []
    for ds in datasets:
        try:
            fileset.add(ds)
        except (ValueError, KeyError, AttributeError):
            loose.append(ds)  # record type without DICOMDIR support -> plain file next to the file-set
    fileset.write(out_dir)
    files = sorted(p for p in out_dir.rglob("*") if p.is_file())
    for number, ds in enumerate(loose):
        path = out_dir / "EXTRA" / f"OBJ{number:04d}"
        path.parent.mkdir(parents=True, exist_ok=True)
        ds.save_as(path, enforce_file_format=True)
        files.append(path)
    return files


def write_zip(source: Path, archive: Path) -> Path:
    """Zip ``source`` (folder) into ``archive`` with relative paths."""
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(source.rglob("*")):
            if path.is_file():
                bundle.write(path, path.relative_to(source).as_posix())
    return archive
