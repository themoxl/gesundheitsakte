"""Synthetic generator: DICOMDIR, series geometry/windows, compressed series, determinism, CLI."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pydicom
from pydicom.pixels.utils import pixel_array

from app.cli import main as cli_main
from app.config import get_settings
from app.modules.imaging.importer import dicomdir_files
from app.modules.imaging.synthetic import generate_study


def test_generator_writes_dicomdir_series_and_presentation(synthetic) -> None:
    study = synthetic.study
    assert (synthetic.cd / "DICOMDIR").is_file()
    assert [s.description for s in study.series] == ["T2 tra", "T1 sag", "FLAIR cor"]
    assert [s.plane for s in study.series] == ["axial", "sagittal", "coronal"]
    assert study.presentation_uid
    # DICOMDIR references every object (CD-style names without extension)
    referenced = dicomdir_files(synthetic.cd / "DICOMDIR")
    assert len(referenced) == synthetic.file_count
    assert all(p.suffix == "" for p in referenced)
    sops = {str(pydicom.dcmread(p, stop_before_pixels=True).SOPInstanceUID) for p in referenced}
    assert study.presentation_uid in sops


def test_series_have_distinct_geometry_windows_and_compression(synthetic) -> None:
    by_series: dict[str, list[pydicom.Dataset]] = {}
    for path in dicomdir_files(synthetic.cd / "DICOMDIR"):
        ds = pydicom.dcmread(path)
        if ds.Modality == "MR":
            by_series.setdefault(str(ds.SeriesDescription), []).append(ds)
    t2, t1, flair = by_series["T2 tra"][0], by_series["T1 sag"][0], by_series["FLAIR cor"][0]
    assert [float(v) for v in t2.ImageOrientationPatient] == [1, 0, 0, 0, 1, 0]
    assert [float(v) for v in t1.ImageOrientationPatient] == [0, 1, 0, 0, 0, -1]
    assert [float(v) for v in flair.ImageOrientationPatient] == [1, 0, 0, 0, 0, -1]
    assert list(t2.WindowCenter) == [600, 450] and t2.WindowCenterWidthExplanation[0] == "STANDARD"
    assert t1.VOILUTFunction == "LINEAR_EXACT" and float(t1.RescaleSlope) == 2.0
    assert flair.VOILUTFunction == "SIGMOID"
    assert flair.file_meta.TransferSyntaxUID.is_compressed
    pixels = pixel_array(flair)  # decodes through pylibjpeg (JPEG 2000) or pydicom (RLE)
    assert pixels.shape == (32, 32) and pixels.max() > 0
    # head phantom: brighter inside than in the corners
    assert pixels[16, 16] > pixels[0, 0]


def test_generator_is_deterministic(tmp_path: Path) -> None:
    first = generate_study(tmp_path / "a", seed="same", size=16, slices=2, dicomdir=False, presentation=False)
    second = generate_study(tmp_path / "b", seed="same", size=16, slices=2, dicomdir=False, presentation=False)
    assert first.study_uid == second.study_uid
    assert [s.sop_uids for s in first.series] == [s.sop_uids for s in second.series]
    a = pydicom.dcmread(sorted(first.files)[0]).pixel_array
    b = pydicom.dcmread(sorted(second.files)[0]).pixel_array
    assert np.array_equal(a, b)
    other = generate_study(tmp_path / "c", seed="other", size=16, slices=2, dicomdir=False, presentation=False)
    assert other.study_uid != first.study_uid


def test_cli_imaging_synthetic(tmp_path: Path, capsys, settings, monkeypatch) -> None:
    monkeypatch.setenv("GA_DATA_DIR", str(settings.data_dir))
    get_settings.cache_clear()  # the CLI reads settings from the environment
    out = tmp_path / "cli-cd"
    code = cli_main(["imaging-synthetic", "--out", str(out), "--size", "16", "--slices", "2", "--zip"])
    assert code == 0
    assert (out / "DICOMDIR").is_file()
    assert out.with_suffix(".zip").is_file()
    assert "Synthetische Studie" in capsys.readouterr().out
    get_settings.cache_clear()
