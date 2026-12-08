"""Frame endpoint (float32 shape/values, headers), previews, thumbnails, info tags, VOI math."""

from __future__ import annotations

import io
import math

import numpy as np
import pydicom
import pytest
from PIL import Image
from pydicom.pixels.utils import pixel_array

from app.modules.imaging.dicom import FrameMeta, apply_voi, display_image, plane
from app.modules.imaging.tests.util import get_frame, series_by_name


def _stored(synthetic, description: str, sop_uid: str) -> pydicom.Dataset:
    from app.modules.imaging.importer import dicomdir_files

    for path in dicomdir_files(synthetic.cd / "DICOMDIR"):
        ds = pydicom.dcmread(path)
        if ds.get("SeriesDescription") == description and ds.SOPInstanceUID == sop_uid:
            return ds
    raise AssertionError("instance not found")


def test_frame_is_float32_with_rescale_applied(admin_client, imported, synthetic) -> None:
    t1 = series_by_name(imported, "T1 sag")
    values, headers = get_frame(admin_client, t1["id"], 1)
    assert values.dtype == np.float32 and values.shape == (32, 32)
    assert headers["content-type"] == "application/octet-stream"
    ds = _stored(synthetic, "T1 sag", headers["x-sop-uid"])
    expected = pixel_array(ds).astype(np.float32) * 2.0 - 100.0  # RescaleSlope 2, Intercept -100
    assert np.allclose(values, expected)
    assert headers["x-voi"] == "LINEAR_EXACT" and float(headers["x-center"]) == 500.0
    assert headers["x-plane"] == "sagittal" and headers["x-index"] == "1" and headers["x-count"] == "4"
    assert headers["x-instance-number"] == "2" and headers["x-frame"] == "0"
    assert math.isclose(float(headers["x-spacing-x"]), 240 / 32)
    # orientation letters: sagittal rows run anterior->posterior, columns superior->inferior
    assert (headers["x-left"], headers["x-right"], headers["x-top"], headers["x-bottom"]) == ("A", "P", "S", "I")


def test_compressed_frame_decodes_losslessly(admin_client, imported, synthetic) -> None:
    flair = series_by_name(imported, "FLAIR cor")
    assert flair["compressed"] is True
    values, headers = get_frame(admin_client, flair["id"], 2)
    ds = _stored(synthetic, "FLAIR cor", headers["x-sop-uid"])
    assert np.array_equal(values, pixel_array(ds).astype(np.float32))
    assert headers["x-voi"] == "SIGMOID"


def test_frames_follow_instance_order_and_bounds(admin_client, imported) -> None:
    t2 = series_by_name(imported, "T2 tra")
    numbers = [int(get_frame(admin_client, t2["id"], i)[1]["x-instance-number"]) for i in range(t2["frameCount"])]
    assert numbers == list(range(1, t2["frameCount"] + 1))
    missing = admin_client.get(f"/api/v1/imaging/series/{t2['id']}/frames/{t2['frameCount']}")
    assert missing.status_code == 404 and missing.json()["detail"]["code"] == "frame_not_found"
    assert admin_client.get("/api/v1/imaging/series/nope/frames/0").status_code == 404


def test_preview_png_and_thumbnail(admin_client, imported) -> None:
    t2 = series_by_name(imported, "T2 tra")
    preview = admin_client.get(
        f"/api/v1/imaging/series/{t2['id']}/frames/3/preview", params={"center": 500, "width": 800, "max_side": 64}
    )
    assert preview.status_code == 200 and preview.headers["content-type"] == "image/png"
    image = Image.open(io.BytesIO(preview.content))
    assert image.size == (32, 32) and image.mode == "L"  # never upscaled beyond the source
    thumb = admin_client.get(t2["thumbnailUrl"])
    assert thumb.status_code == 200 and Image.open(io.BytesIO(thumb.content)).size == (32, 32)
    bad = admin_client.get(f"/api/v1/imaging/series/{t2['id']}/frames/3/preview", params={"width": -1})
    assert bad.status_code == 422


def test_info_tags_exclude_patient_identifiers(admin_client, imported) -> None:
    t2 = series_by_name(imported, "T2 tra")
    info = admin_client.get(f"/api/v1/imaging/series/{t2['id']}/info", params={"index": 2}).json()
    keywords = {tag["keyword"] for tag in info["tags"]}
    assert {"Modality", "SeriesDescription", "WindowCenter", "TransferSyntaxUID", "RepetitionTime"} <= keywords
    assert not keywords & {"PatientName", "PatientID", "PatientBirthDate"}
    assert all("Beispiel" not in tag["value"] for tag in info["tags"])
    assert info["instanceNumber"] == 3 and info["series"]["id"] == t2["id"]


def test_series_read_exposes_window_presets(admin_client, imported) -> None:
    t2 = series_by_name(imported, "T2 tra")
    assert [w["explanation"] for w in t2["windows"]] == ["STANDARD", "KONTRAST"]
    single = admin_client.get(f"/api/v1/imaging/series/{t2['id']}").json()
    assert single["seriesUid"] and single["label"] == "T2 tra"


# --- VOI math (PS3.3 C.11.2.1.2) -----------------------------------------------------------------
def test_linear_function_matches_dicom_definition() -> None:
    values = np.array([0.0, 39.5, 40.0, 100.0, 160.5, 200.0])
    out = apply_voi(values, center=100.0, width=121.0, function="LINEAR")
    # x <= c - 0.5 - (w-1)/2 = 39.5 -> 0; x > c - 0.5 + (w-1)/2 = 159.5 -> 1
    assert out[0] == 0 and out[1] == 0
    assert out[2] == pytest.approx((40 - 99.5) / 120 + 0.5)
    assert out[3] == pytest.approx((100 - 99.5) / 120 + 0.5)
    assert out[4] == 1 and out[5] == 1


def test_linear_width_one_is_a_threshold() -> None:
    out = apply_voi(np.array([9.4, 9.5, 9.6]), center=10.0, width=1.0, function="LINEAR")
    assert out.tolist() == [0.0, 0.0, 1.0]


def test_linear_exact_and_sigmoid() -> None:
    exact = apply_voi(np.array([50.0, 100.0, 150.0, 175.0]), center=100.0, width=100.0, function="LINEAR_EXACT")
    assert exact.tolist() == [0.0, 0.5, 1.0, 1.0]
    sigmoid = apply_voi(np.array([100.0, 150.0, 50.0]), center=100.0, width=100.0, function="SIGMOID")
    assert sigmoid[0] == pytest.approx(0.5)
    assert sigmoid[1] == pytest.approx(1 / (1 + math.exp(-2)))
    assert sigmoid[2] == pytest.approx(1 / (1 + math.exp(2)))
    assert apply_voi(np.array([1.0]), 0.0, 1.0, "UNKNOWN")[0] == apply_voi(np.array([1.0]), 0.0, 1.0, "LINEAR")[0]


def test_display_image_inverts_monochrome1_and_keeps_aspect() -> None:
    values = np.tile(np.array([0.0, 0.0, 100.0, 100.0], dtype=np.float32), (4, 1))
    meta = FrameMeta(4, 4, 50.0, 100.0, "LINEAR_EXACT", True, "axial", "", "", "", "", 2.0, 1.0, "dicom")
    image = display_image(values, meta, max_side=8)
    assert image.size == (4, 2)  # spacing x=2 mm, y=1 mm -> twice as wide; never larger than the source
    pixels = np.asarray(image)
    assert pixels[0, 0] > pixels[0, -1]  # inverted: low values bright


def test_plane_from_orientation() -> None:
    assert plane(np.array([1, 0, 0, 0, 1, 0], dtype=float)) == "axial"
    assert plane(np.array([0, 1, 0, 0, 0, -1], dtype=float)) == "sagittal"
    assert plane(np.array([1, 0, 0, 0, 0, -1], dtype=float)) == "coronal"
    assert plane(None) == ""
