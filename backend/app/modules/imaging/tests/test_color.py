"""Color DICOM objects (RGB, YBR_FULL, PALETTE COLOR, JPEG baseline YBR_FULL_422; single- and multi-frame):
header parsing, import, true-color frame images, thumbnails/previews, info tags, access, re-import of objects an
older version skipped, the AI basket and the migration. All objects are synthetic (``synthetic.py``)."""

from __future__ import annotations

import base64
import hashlib
import io
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pytest
from alembic import command
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select

from app.core.ai.tests.fakes import FakeLLM, add_local_provider, openai_reply
from app.initdb import alembic_config
from app.modules.imaging import dicom
from app.modules.imaging.models import ImagingInstance, ImagingSeries
from app.modules.imaging.synthetic import (
    SeriesSpec,
    SyntheticStudy,
    build_color_image,
    color_size,
    default_color_series,
    expected_color,
    generate_study,
    write_zip,
)
from app.modules.imaging.tests.util import get_frame, series_by_name

API = "/api/v1/imaging"
SIZE = 32
ROWS, COLUMNS = color_size(SIZE)
COLOR = default_color_series()
COLOR_OBJECTS = sum(spec.instances for spec in COLOR)
COLOR_FRAMES = sum(spec.instances * spec.frames for spec in COLOR)
GRAY_SLICES = 3
# max / mean absolute difference allowed against the synthetic source (YBR rounding, lossy JPEG)
TOLERANCE = {"RGB": (0, 0.0), "PALETTE COLOR": (0, 0.0), "YBR_FULL": (2, 1.0), "YBR_FULL_422": (16, 2.0)}


@dataclass
class ColorCd:
    study: SyntheticStudy
    cd: Path
    zip_path: Path

    @property
    def files(self) -> list[Path]:
        return [p for p in self.study.files if p.name != "DICOMDIR"]


@pytest.fixture(scope="session")
def color_cd(tmp_path_factory: pytest.TempPathFactory) -> ColorCd:
    root = tmp_path_factory.mktemp("color")
    gray = SeriesSpec(1, "T2 tra", "axial", "t2", GRAY_SLICES, 5.0, ([600.0], [1200.0], "LINEAR", []))
    study = generate_study(root / "cd", seed="color", size=SIZE, presentation=False, series=[gray], color=COLOR)
    return ColorCd(study=study, cd=root / "cd", zip_path=write_zip(root / "cd", root / "cd.zip"))


def _detail(client: TestClient, person_id: str) -> dict:
    studies = client.get(f"{API}/studies", params={"person_id": person_id}).json()
    assert studies["total"] == 1
    return client.get(f"{API}/studies/{studies['items'][0]['id']}").json()


@pytest.fixture
def color_imported(admin_client: TestClient, person: dict, color_cd: ColorCd, import_zip) -> dict:
    import_zip(admin_client, person["id"], color_cd.zip_path.read_bytes())
    return _detail(admin_client, person["id"])


def _image(client: TestClient, series_id: str, index: int, **params) -> tuple[Image.Image, dict[str, str]]:
    response = client.get(f"{API}/series/{series_id}/frames/{index}/image", params=params)
    assert response.status_code == 200, response.text
    image = Image.open(io.BytesIO(response.content))
    image.load()
    return image, {k.lower(): v for k, v in response.headers.items()}


def _assert_close(image: Image.Image, expected: np.ndarray, photometric: str) -> None:
    assert image.mode == "RGB" and image.size == (expected.shape[1], expected.shape[0])
    diff = np.abs(np.asarray(image, dtype=np.int16) - expected.astype(np.int16))
    worst, mean = TOLERANCE[photometric]
    assert int(diff.max()) <= worst and float(diff.mean()) <= mean, (photometric, int(diff.max()), float(diff.mean()))


# --- header ----------------------------------------------------------------------------------------
def test_parse_header_accepts_color_and_rejects_unsupported_layouts() -> None:
    study = {"seed": "hdr", "study_uid": "2.25.1", "patient_name": "Beispiel^Jonas", "patient_id": "DEMO",
             "birth_date": "19810902", "sex": "M", "accession": "SYN1", "description": "synthetisch"}  # fmt: skip
    from datetime import date

    for spec in COLOR:
        ds, _sop = build_color_image(spec, "2.25.2", 0, study, date(2026, 3, 12), SIZE)
        header = dicom.parse_header(ds)
        assert (header.kind, header.color, header.photometric) == ("image", True, spec.photometric)
        assert header.frame_count == spec.frames and (header.rows, header.columns) == (ROWS, COLUMNS)
        assert header.windows == [] and header.window_center is None and header.rescale_slope is None
    ds, _sop = build_color_image(COLOR[0], "2.25.2", 0, study, date(2026, 3, 12), SIZE)
    for photometric, samples in (("YBR_PARTIAL_420", 3), ("RGB", 1), ("PALETTE COLOR", 3), ("MONOCHROME2", 3)):
        ds.PhotometricInterpretation, ds.SamplesPerPixel = photometric, samples
        header = dicom.parse_header(ds)
        assert (header.kind, header.reason, header.color) == ("other", "unsupported_photometric", False), photometric


# --- import ----------------------------------------------------------------------------------------
def test_import_indexes_color_series_and_keeps_originals(
    admin_client: TestClient, app: FastAPI, person: dict, color_cd: ColorCd, import_zip
) -> None:
    result = import_zip(admin_client, person["id"], color_cd.zip_path.read_bytes())["result"]
    assert result["new_instances"] == GRAY_SLICES + COLOR_OBJECTS
    assert result["skipped"] == 0 and result["errors"] == 0 and result["skip_reasons"] == {}
    detail = _detail(admin_client, person["id"])
    gray = series_by_name(detail, "T2 tra")
    assert gray["color"] is False and gray["photometric"] == "MONOCHROME2"
    for spec in COLOR:
        series = series_by_name(detail, spec.description)
        assert series["color"] is True and series["photometric"] == spec.photometric
        assert series["frameCount"] == spec.instances * spec.frames and series["instanceCount"] == spec.instances
        assert (series["rows"], series["columns"]) == (ROWS, COLUMNS)
        assert series["windows"] == [] and series["windowCenter"] is None
    assert detail["seriesCount"] == 1 + len(COLOR) and detail["frameCount"] == GRAY_SLICES + COLOR_FRAMES
    # the study thumbnail and starting series prefer grayscale stacks over 3D renderings
    assert detail["thumbnailUrl"] == f"{API}/series/{gray['id']}/thumbnail"
    # originals stored unchanged (same bytes), color flagged per instance
    sources = {hashlib.sha256(p.read_bytes()).hexdigest() for p in color_cd.files}
    with app.state.db.session() as session:
        instances = list(session.scalars(select(ImagingInstance)))
        assert {i.sha256 for i in instances} == sources
        assert sum(i.color for i in instances) == COLOR_OBJECTS
        for instance in instances:
            stored = app.state.settings.data_dir / instance.file_path
            assert hashlib.sha256(stored.read_bytes()).hexdigest() == instance.sha256


# --- frames ----------------------------------------------------------------------------------------
def test_color_frames_are_true_color_images(admin_client: TestClient, color_imported: dict) -> None:
    for spec in COLOR:
        series = series_by_name(color_imported, spec.description)
        for index in range(series["frameCount"]):
            image, headers = _image(admin_client, series["id"], index)
            assert headers["content-type"] == "image/png"
            assert headers["x-color"] == "1" and headers["x-photometric"] == spec.photometric
            assert (headers["x-width"], headers["x-height"]) == (str(COLUMNS), str(ROWS))
            assert headers["x-index"] == str(index) and headers["x-count"] == str(series["frameCount"])
            assert "x-center" not in headers and "x-window" not in headers  # never windowed
            number, frame = divmod(index, spec.frames)
            assert headers["x-instance-number"] == str(number + 1) and headers["x-frame"] == str(frame)
            assert headers["x-sop-uid"] and float(headers["x-spacing-x"]) == 1.0
            _assert_close(image, expected_color(spec, number, frame, ROWS, COLUMNS), spec.photometric)


def test_image_endpoint_webp_grayscale_and_errors(admin_client: TestClient, color_imported: dict) -> None:
    vrt = series_by_name(color_imported, "VRT farbig")
    image, headers = _image(admin_client, vrt["id"], 1, format="webp")
    assert headers["content-type"] == ("image/webp" if dicom.webp_available() else "image/png")
    _assert_close(image, expected_color(COLOR[0], 1, 0, ROWS, COLUMNS), "RGB")  # lossless
    # grayscale frames: default window as 8-bit grayscale (the viewer keeps using float32 for them)
    gray = series_by_name(color_imported, "T2 tra")
    image, headers = _image(admin_client, gray["id"], 1)
    assert image.mode == "L" and image.size == (SIZE, SIZE)
    assert headers["x-color"] == "0" and float(headers["x-center"]) == 600.0
    bad = admin_client.get(f"{API}/series/{vrt['id']}/frames/0/image", params={"format": "gif"})
    assert bad.status_code == 422
    missing = admin_client.get(f"{API}/series/{vrt['id']}/frames/{vrt['frameCount']}/image")
    assert missing.status_code == 404 and missing.json()["detail"]["code"] == "frame_not_found"


def test_float_frames_refuse_color_and_grayscale_stays_float(admin_client: TestClient, color_imported: dict) -> None:
    vrt = series_by_name(color_imported, "VRT farbig")
    refused = admin_client.get(f"{API}/series/{vrt['id']}/frames/0")
    assert refused.status_code == 422 and refused.json()["detail"]["code"] == "frame_is_color"
    values, headers = get_frame(admin_client, series_by_name(color_imported, "T2 tra")["id"], 0)
    assert values.dtype == np.float32 and values.shape == (SIZE, SIZE)
    assert headers["content-type"] == "application/octet-stream" and "x-color" not in headers


def test_color_thumbnail_preview_and_info(admin_client: TestClient, color_imported: dict) -> None:
    for spec in COLOR:
        series = series_by_name(color_imported, spec.description)
        thumb = admin_client.get(series["thumbnailUrl"])
        assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/png"
        number, frame = divmod(series["frameCount"] // 2, spec.frames)  # middle stack position
        _assert_close(Image.open(io.BytesIO(thumb.content)), expected_color(spec, number, frame, ROWS, COLUMNS),
                      spec.photometric)  # fmt: skip
    vrt = series_by_name(color_imported, "VRT farbig")
    preview = admin_client.get(f"{API}/series/{vrt['id']}/frames/2/preview", params={"center": 5, "width": 3})
    assert preview.status_code == 200 and preview.headers["content-type"] == "image/png"
    _assert_close(Image.open(io.BytesIO(preview.content)), expected_color(COLOR[0], 2, 0, ROWS, COLUMNS), "RGB")
    info = admin_client.get(f"{API}/series/{vrt['id']}/info", params={"index": 1}).json()
    tags = {tag["keyword"]: tag["value"] for tag in info["tags"]}
    assert tags["PhotometricInterpretation"] == "RGB" and tags["SamplesPerPixel"] == "3"
    assert "VRT" in tags["ImageType"] and info["series"]["color"] is True
    assert "PatientName" not in tags


def test_color_routes_check_person_access(member_client: TestClient, person: dict, color_imported: dict, grant) -> None:
    vrt = series_by_name(color_imported, "VRT farbig")
    urls = [
        f"{API}/series/{vrt['id']}/frames/0/image",
        f"{API}/series/{vrt['id']}/frames/0/preview",
        f"{API}/series/{vrt['id']}/thumbnail",
        f"{API}/series/{vrt['id']}/info",
        f"{API}/series/{vrt['id']}",
    ]
    for url in urls:
        response = member_client.get(url)
        assert response.status_code == 403 and response.json()["detail"]["code"] == "person_access_denied", url
    grant(person["id"], "read")
    for url in urls:
        assert member_client.get(url).status_code == 200, url
    assert member_client.post(f"{API}/uploads", json={"personId": person["id"]}).status_code == 403
    assert member_client.delete(f"{API}/studies/{color_imported['id']}").status_code == 403


# --- re-import ------------------------------------------------------------------------------------
def test_reimport_adds_color_objects_an_older_version_skipped(
    admin_client: TestClient, app: FastAPI, person: dict, color_cd: ColorCd, import_zip, monkeypatch
) -> None:
    original = dicom.parse_header

    def before_color_support(ds):  # the old rule: everything that is not MONOCHROME1/2 was skipped
        header = original(ds)
        if header.color:
            header.kind, header.reason, header.color = "other", "not_grayscale", False
        return header

    monkeypatch.setattr(dicom, "parse_header", before_color_support)
    first = import_zip(admin_client, person["id"], color_cd.zip_path.read_bytes())["result"]
    assert first["new_instances"] == GRAY_SLICES and first["skipped"] == COLOR_OBJECTS
    assert first["skip_reasons"] == {"not_grayscale": COLOR_OBJECTS}
    before = _detail(admin_client, person["id"])
    assert [s["description"] for s in before["series"]] == ["T2 tra"]

    monkeypatch.undo()
    second = import_zip(admin_client, person["id"], color_cd.zip_path.read_bytes())["result"]
    assert second["new_instances"] == COLOR_OBJECTS and second["duplicates"] == GRAY_SLICES
    assert second["skipped"] == 0 and second["study_ids"] == [before["id"]]
    after = _detail(admin_client, person["id"])
    assert after["id"] == before["id"] and after["storagePath"] == before["storagePath"]
    assert after["seriesCount"] == 1 + len(COLOR) and after["frameCount"] == GRAY_SLICES + COLOR_FRAMES
    assert sorted(s["description"] for s in after["series"] if s["color"]) == sorted(s.description for s in COLOR)
    vrt = series_by_name(after, "VRT farbig")
    assert admin_client.get(vrt["thumbnailUrl"]).status_code == 200
    _assert_close(_image(admin_client, vrt["id"], 0)[0], expected_color(COLOR[0], 0, 0, ROWS, COLUMNS), "RGB")
    with app.state.db.session() as session:
        gray = session.scalar(select(ImagingSeries).where(ImagingSeries.description == "T2 tra"))
        assert gray is not None and gray.color is False and gray.frame_count == GRAY_SLICES
    # a third run changes nothing
    third = import_zip(admin_client, person["id"], color_cd.zip_path.read_bytes())["result"]
    assert third["new_instances"] == 0 and third["duplicates"] == GRAY_SLICES + COLOR_OBJECTS


# --- AI basket ------------------------------------------------------------------------------------
def test_ai_preview_sends_color_slices_in_color(admin_client: TestClient, person: dict, color_imported: dict) -> None:
    add_local_provider(admin_client, supportsVision=True)
    vrt, gray = series_by_name(color_imported, "VRT farbig"), series_by_name(color_imported, "T2 tra")
    body = {
        "personId": person["id"],
        "studyId": color_imported["id"],
        "frames": [{"seriesId": vrt["id"], "index": 1, "center": 5, "width": 3}, {"seriesId": gray["id"], "index": 0}],
        "question": "Was ist zu sehen?",
    }
    response = admin_client.post(f"{API}/ai/preview", json=body)
    assert response.status_code == 201, response.text
    preview = response.json()
    first, second = (image["label"] for image in preview["images"])
    assert "Farbbild (RGB), ohne Fensterung" in first and "Fenstermitte" not in first
    assert "Fenstermitte 600, Breite 1200" in second
    with FakeLLM(openai_reply("Auf [B1] ist eine farbige Ansicht zu sehen.")).installed() as fake:
        answer = admin_client.post(f"{API}/ai/ask", json={"previewId": preview["id"], "sha256": preview["sha256"]})
        assert answer.status_code == 200, answer.text
        parts = fake.bodies()[0]["messages"][-1]["content"]
    urls = [p["image_url"]["url"] for p in parts if p.get("type") == "image_url"]
    sent = Image.open(io.BytesIO(base64.b64decode(urls[0].split(",", 1)[1])))
    _assert_close(sent, expected_color(COLOR[0], 1, 0, ROWS, COLUMNS), "RGB")  # true color, window ignored


# --- migration ------------------------------------------------------------------------------------
def test_migration_round_trip_keeps_color_flags(app: FastAPI, color_imported: dict) -> None:
    db = app.state.db
    config = alembic_config(db)
    command.downgrade(config, "eb3222bcfe9e")
    command.upgrade(config, "head")
    with db.session() as session:
        flags = {s.description: s.color for s in session.scalars(select(ImagingSeries))}
        assert flags == {"T2 tra": False, **{spec.description: True for spec in COLOR}}
        assert sum(i.color for i in session.scalars(select(ImagingInstance))) == COLOR_OBJECTS
