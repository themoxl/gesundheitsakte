"""Import paths: ZIP, chunked folder upload, CLI; DICOMDIR, dedupe, ordering, safety."""

from __future__ import annotations

import argparse
import io
import stat
import zipfile
from pathlib import Path

import pydicom
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydicom.dataset import Dataset, FileMetaDataset
from pydicom.uid import UID, ExplicitVRLittleEndian, generate_uid
from sqlalchemy import select

from app.modules.imaging.importer import ImportInputError, extract_zip
from app.modules.imaging.models import ImagingInstance
from app.modules.imaging.storage import short_hash
from app.modules.imaging.synthetic import SeriesSpec, generate_study, write_zip
from app.modules.imaging.tests.util import get_frame, series_by_name
from app.plugins import CliContext


def test_zip_import_indexes_study_and_stores_read_only_originals(
    admin_client: TestClient, person: dict, synthetic, import_zip, app: FastAPI, settings
) -> None:
    job = import_zip(admin_client, person["id"], synthetic.zip_bytes)
    result = job["result"]
    assert result["phase"] == "done"
    assert result["new_instances"] == synthetic.file_count
    assert result["duplicates"] == 0 and result["errors"] == 0
    assert result["presentation_states"] == 1
    studies = admin_client.get("/api/v1/imaging/studies", params={"person_id": person["id"]}).json()
    study = studies["items"][0]
    assert study["studyUid"] == synthetic.study.study_uid
    assert study["seriesCount"] == 3 and study["presentationStates"] == 1
    assert study["modalities"] == ["MR"] and study["studyDate"] == "2026-03-12"
    assert study["thumbnailUrl"].endswith("/thumbnail")
    detail = admin_client.get(f"/api/v1/imaging/studies/{study['id']}").json()
    assert [s["description"] for s in detail["series"]] == ["T2 tra", "T1 sag", "FLAIR cor"]
    assert [s["orientation"] for s in detail["series"]] == ["axial", "sagittal", "coronal"]
    assert series_by_name(detail, "FLAIR cor")["compressed"] is True
    # originals: library/<slug>/imaging/<date>_<modality>-<region>_<id>/..., read-only, unchanged bytes
    folder = f"2026-03-12_mrt-schaedel-synthetisch_{short_hash(synthetic.study.study_uid, 8)}"
    assert study["storagePath"] == f"library/{person['slug']}/imaging/{folder}"
    root = settings.data_dir / study["storagePath"]
    assert [p.name for p in root.parent.iterdir()] == [folder]
    files = sorted(p for p in root.rglob("*") if p.is_file())
    assert len(files) == synthetic.file_count
    assert not files[0].stat().st_mode & stat.S_IWRITE
    with app.state.db.session() as session:
        sops = set(session.scalars(select(ImagingInstance.sop_uid)))
    assert synthetic.study.presentation_uid in sops
    # upload session cleaned up after the job
    assert not any((settings.tmp_dir / "imaging-uploads").glob("*/session.json"))


def test_reimport_is_deduplicated_by_sop_instance_uid(admin_client, person, synthetic, import_zip) -> None:
    import_zip(admin_client, person["id"], synthetic.zip_bytes)
    second = import_zip(admin_client, person["id"], synthetic.zip_bytes)["result"]
    assert second["new_instances"] == 0
    assert second["duplicates"] == synthetic.file_count
    studies = admin_client.get("/api/v1/imaging/studies", params={"person_id": person["id"]}).json()
    assert studies["total"] == 1 and studies["items"][0]["instanceCount"] == synthetic.file_count - 1


def test_same_study_for_another_person_is_separate(admin_client, synthetic, import_zip) -> None:
    from tests.helpers import create_person

    first, second = create_person(admin_client, "Erste Person"), create_person(admin_client, "Zweite Person")
    import_zip(admin_client, first["id"], synthetic.zip_bytes)
    assert import_zip(admin_client, second["id"], synthetic.zip_bytes)["result"]["new_instances"] > 0


def test_chunked_folder_upload_with_relative_paths(
    admin_client: TestClient, person: dict, synthetic, app: FastAPI, run_jobs
) -> None:
    created = admin_client.post("/api/v1/imaging/uploads", json={"personId": person["id"]})
    assert created.status_code == 201, created.text
    upload = created.json()
    assert upload["maxRequestBytes"] > 0
    files = sorted(p for p in synthetic.cd.rglob("*") if p.is_file())
    big, small = files[-1], files[:-1]
    # batch of small files: multipart + parallel `paths`
    payload = [("files", (p.name, p.read_bytes(), "application/dicom")) for p in small]
    paths = [f"CD/{p.relative_to(synthetic.cd).as_posix()}" for p in small]
    response = admin_client.post(f"/api/v1/imaging/uploads/{upload['id']}/files", files=payload, data={"paths": paths})
    assert response.status_code == 200, response.text
    assert response.json()["received"] == len(small)
    # one file in two raw chunks, with an offset mismatch in between
    data = big.read_bytes()
    rel = f"CD/{big.relative_to(synthetic.cd).as_posix()}"
    url = f"/api/v1/imaging/uploads/{upload['id']}/chunk"
    headers = {"Content-Type": "application/octet-stream"}
    first = admin_client.put(url, params={"path": rel, "offset": 0}, content=data[:100], headers=headers)
    assert first.status_code == 200, first.text
    wrong = admin_client.put(url, params={"path": rel, "offset": 5}, content=data[100:], headers=headers)
    assert wrong.status_code == 409 and wrong.json()["detail"]["size"] == 100
    rest = admin_client.put(url, params={"path": rel, "offset": 100}, content=data[100:], headers=headers)
    assert rest.status_code == 200 and rest.json()["fileCount"] == len(files)
    # path traversal is refused
    evil = admin_client.put(url, params={"path": "../../evil.dcm", "offset": 0}, content=b"x", headers=headers)
    assert evil.status_code == 400 and evil.json()["detail"]["code"] == "invalid_path"
    started = admin_client.post(f"/api/v1/imaging/uploads/{upload['id']}/commit")
    assert started.status_code == 202, started.text
    job_id = started.json()["jobId"]
    queued = admin_client.get(f"/api/v1/jobs/{job_id}").json()
    assert queued["status"] == "queued" and queued["result"]["phase"] == "queued"
    run_jobs(app)
    job = admin_client.get(f"/api/v1/jobs/{job_id}").json()
    assert job["status"] == "done"
    assert job["result"]["new_instances"] == synthetic.file_count  # DICOMDIR used, every object once
    listed = admin_client.get("/api/v1/jobs", params={"type": "imaging.import", "person_id": person["id"]}).json()
    assert listed["total"] == 1


def test_empty_upload_cannot_be_committed_and_can_be_aborted(admin_client, person) -> None:
    upload = admin_client.post("/api/v1/imaging/uploads", json={"personId": person["id"]}).json()
    empty = admin_client.post(f"/api/v1/imaging/uploads/{upload['id']}/commit")
    assert empty.status_code == 400 and empty.json()["detail"]["code"] == "upload_empty"
    assert admin_client.delete(f"/api/v1/imaging/uploads/{upload['id']}").status_code == 204
    assert admin_client.post(f"/api/v1/imaging/uploads/{upload['id']}/commit").status_code == 404


def test_broken_zip_fails_the_job_permanently(admin_client, person, app: FastAPI, run_jobs) -> None:
    response = admin_client.post(
        "/api/v1/imaging/imports",
        data={"person_id": person["id"]},
        files={"files": ("broken.zip", b"PK\x03\x04garbage-not-a-zip", "application/zip")},
    )
    run_jobs(app)
    job = admin_client.get(f"/api/v1/jobs/{response.json()['jobId']}").json()
    assert job["status"] == "failed" and "zip" in job["error"]


def test_zip_slip_entries_never_escape(tmp_path: Path) -> None:
    archive = tmp_path / "evil.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("../../outside.dcm", b"x" * 10)
        bundle.writestr("ok/inside.dcm", b"y" * 10)
    dest = tmp_path / "out"
    extract_zip(archive, dest)
    assert (dest / "ok" / "inside.dcm").is_file()
    assert not (tmp_path / "outside.dcm").exists()
    assert not any(p.name == "outside.dcm" for p in tmp_path.rglob("*"))


def test_zip_bomb_like_entry_is_rejected(tmp_path: Path) -> None:
    archive = tmp_path / "bomb.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("zeros.bin", b"\0" * (70 * 1024 * 1024))
    try:
        extract_zip(archive, tmp_path / "out")
    except ImportInputError:
        pass
    else:  # pragma: no cover
        raise AssertionError("expected ImportInputError")


def _sr_dataset(path: Path) -> None:
    """A non-image DICOM object (structured report without pixels) - must be skipped, not fail."""
    sop = generate_uid()
    ds = Dataset()
    ds.file_meta = FileMetaDataset()
    ds.file_meta.MediaStorageSOPClassUID = UID("1.2.840.10008.5.1.4.1.1.88.11")
    ds.file_meta.MediaStorageSOPInstanceUID = UID(sop)
    ds.file_meta.TransferSyntaxUID = ExplicitVRLittleEndian
    ds.SOPClassUID = "1.2.840.10008.5.1.4.1.1.88.11"
    ds.SOPInstanceUID = sop
    ds.StudyInstanceUID = generate_uid()
    ds.SeriesInstanceUID = generate_uid()
    ds.Modality = "SR"
    ds.save_as(path, enforce_file_format=True)


def test_cli_import_folder_without_dicomdir_sorts_by_position(
    admin_client: TestClient, person: dict, app: FastAPI, settings, tmp_path: Path, capsys
) -> None:
    spec = SeriesSpec(1, "T2 ohne Nummern", "axial", "t2", 5, 4.0, ([600.0], [1200.0], "LINEAR", []))
    spec.instance_numbers = False
    source = tmp_path / "folder"
    generate_study(source, seed="cli", size=16, dicomdir=False, presentation=False, series=[spec])
    _sr_dataset(source / "report.dcm")
    (source / "readme.txt").write_text("kein DICOM", encoding="utf-8")
    ctx = CliContext(settings=settings, registry=app.state.registry)
    command = app.state.registry.cli_commands["import-dicom"]
    args = argparse.Namespace(path=str(source), person=person["slug"], no_thumbnails=False)
    try:
        assert command.run(args, ctx) == 0
        out = capsys.readouterr().out
        assert "5 neu" in out and "1 übersprungen" in out
        missing = argparse.Namespace(path=str(source), person="gibt-es-nicht", no_thumbnails=False)
        assert command.run(missing, ctx) == 2
    finally:
        if ctx._db is not None:
            ctx._db.dispose()
    studies = admin_client.get("/api/v1/imaging/studies", params={"person_id": person["id"]}).json()
    detail = admin_client.get(f"/api/v1/imaging/studies/{studies['items'][0]['id']}").json()
    series = detail["series"][0]
    assert series["sortMode"] == "position" and series["frameCount"] == 5
    positions = []
    for index in range(5):
        _values, headers = get_frame(admin_client, series["id"], index)
        assert headers["x-instance-number"] == ""
        positions.append(headers["x-sop-uid"])
    with app.state.db.session() as session:
        rows = {r.sop_uid: r.distance for r in session.scalars(select(ImagingInstance))}
    distances = [rows[sop] for sop in positions]
    assert distances == sorted(distances)


def test_cli_import_zip_and_single_dicomdir_file(admin_client, person, app: FastAPI, settings, synthetic) -> None:
    ctx = CliContext(settings=settings, registry=app.state.registry)
    command = app.state.registry.cli_commands["import-dicom"]
    try:
        assert (
            command.run(
                argparse.Namespace(path=str(synthetic.zip_path), person=person["slug"], no_thumbnails=True), ctx
            )
            == 0
        )
        # pointing at the DICOMDIR file itself imports the file-set (all duplicates now)
        args = argparse.Namespace(path=str(synthetic.cd / "DICOMDIR"), person=person["slug"], no_thumbnails=True)
        assert command.run(args, ctx) == 0
    finally:
        if ctx._db is not None:
            ctx._db.dispose()
    studies = admin_client.get("/api/v1/imaging/studies", params={"person_id": person["id"]}).json()
    assert studies["total"] == 1 and studies["items"][0]["seriesCount"] == 3


def test_presentation_state_window_becomes_default(admin_client, imported: dict) -> None:
    t2 = series_by_name(imported, "T2 tra")
    _values, first = get_frame(admin_client, t2["id"], 0)
    assert first["x-window-source"] == "presentation"
    assert float(first["x-center"]) == 520.0 and float(first["x-window"]) == 640.0
    _values, later = get_frame(admin_client, t2["id"], 5)
    assert later["x-window-source"] == "dicom" and float(later["x-center"]) == 600.0


def test_zip_with_nested_folder_and_extra_files(admin_client, person, synthetic, import_zip, tmp_path: Path) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        for path in sorted(synthetic.cd.rglob("*")):
            if path.is_file():
                bundle.write(path, f"MEINE CD/{path.relative_to(synthetic.cd).as_posix()}")
        bundle.writestr("MEINE CD/AUTORUN.INF", "[autorun]")
    result = import_zip(admin_client, person["id"], buffer.getvalue())["result"]
    assert result["new_instances"] == synthetic.file_count and result["errors"] == 0


def test_dicomdir_parsing_is_case_insensitive(tmp_path: Path) -> None:
    from app.modules.imaging.importer import dicomdir_files

    study = generate_study(tmp_path / "cd", seed="case", size=16, slices=2, presentation=False)
    # simulate a CD copied to a case-sensitive file system with lower-case names
    for path in sorted((tmp_path / "cd").rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if path.name != "DICOMDIR" and path.name != path.name.lower():
            path.rename(path.with_name(path.name.lower()))
    found = dicomdir_files(tmp_path / "cd" / "DICOMDIR")
    assert len(found) == sum(s.slices for s in study.series)
    assert all(pydicom.dcmread(p, stop_before_pixels=True).SOPInstanceUID for p in found)


def test_write_zip_round_trip(tmp_path: Path, synthetic) -> None:
    archive = write_zip(synthetic.cd, tmp_path / "x.zip")
    with zipfile.ZipFile(archive) as bundle:
        assert "DICOMDIR" in bundle.namelist()


def test_stale_upload_sessions_are_removed(settings) -> None:
    import os
    import time

    from app.modules.imaging.storage import create_session, drop_stale_sessions, mark_committed

    old = create_session(settings, "p", "u")
    fresh = create_session(settings, "p", "u")
    queued = create_session(settings, "p", "u")
    mark_committed(queued)
    past = time.time() - 72 * 3600
    for item in (old, queued):
        os.utime(item.root / "session.json", (past, past))
    assert drop_stale_sessions(settings) == 1
    assert not old.root.exists() and fresh.root.exists() and queued.root.exists()
