"""Backup: consistent snapshot with manifest, verified restore into an empty dir, tamper/path checks,
admin API (job, list, download, verify, delete, auto), CLI commands."""

from __future__ import annotations

import argparse
import json
import sqlite3
import zipfile
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings
from app.core.backup import service
from app.core.backup.plugin import AUTO_JOB, _run_backup, _run_restore
from app.core.jobs.models import Job
from app.db import utcnow
from app.plugins import CliContext
from tests.helpers import ORIGIN, PASSWORD, make_pdf, upload


@pytest.fixture
def filled(admin_client: TestClient, person: dict, app: FastAPI, run_jobs) -> dict:
    document = upload(admin_client, person["id"], make_pdf([["Sicherungsbefund"]]), "a.pdf")["document"]
    run_jobs(app)  # renders page images into derived/
    admin_client.post("/api/v1/notes", json={"targetType": "person", "targetId": person["id"], "text": "Gesichert"})
    return document


def test_create_verify_restore_roundtrip(filled: dict, settings: Settings, tmp_path: Path, make_app) -> None:
    result = service.create_backup(settings, tmp_path / "out")
    assert result.path.parent == tmp_path / "out" and service.NAME_RE.match(result.path.name)
    archive = zipfile.ZipFile(result.path)
    names = set(archive.namelist())
    assert "app.db" in names and "manifest.json" in names
    assert any(n.startswith("library/") for n in names) and any(n.startswith("derived/") for n in names)
    assert not any(n.startswith(("tmp/", "backups/", "inbox/")) or n == "secret.key" for n in names)
    manifest = json.loads(archive.read("manifest.json"))
    assert manifest["format"] == "gesundheitsakte-backup" and manifest["counts"]["library"] == 1
    archive.close()
    assert service.verify_backup(result.path)["created_at"] == manifest["created_at"]

    target = tmp_path / "restored"
    restored = service.restore_backup(result.path, target)
    assert restored.files == len(manifest["files"])
    connection = sqlite3.connect(target / "app.db")
    try:
        assert connection.execute("SELECT count(*) FROM document").fetchone()[0] == 1
        assert connection.execute("SELECT text FROM note").fetchone()[0] == "Gesichert"
    finally:
        connection.close()
    library = [p for p in (target / "library").rglob("*") if p.is_file()]
    assert (
        len(library) == 1
        and library[0].read_bytes() == next((settings.data_dir / "library").rglob("*.pdf")).read_bytes()
    )

    # the restored directory works as data dir: login and the document are there
    app2 = make_app(data_dir=target)
    with TestClient(app2, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        assert client.post("/api/v1/auth/login", json={"username": "admin", "password": PASSWORD}).status_code == 200
        documents = client.get("/api/v1/documents").json()
        assert documents["total"] == 1 and documents["items"][0]["id"] == filled["id"]
        assert client.get(f"/api/v1/documents/{filled['id']}/file").status_code == 200


def test_restore_refuses_non_empty_target(filled: dict, settings: Settings, tmp_path: Path) -> None:
    backup = service.create_backup(settings).path
    assert backup.parent == settings.backups_dir
    with pytest.raises(service.BackupError, match="not empty"):
        service.restore_backup(backup, settings.data_dir)
    empty_dirs = tmp_path / "fresh"
    (empty_dirs / "library").mkdir(parents=True)
    (empty_dirs / "tmp").mkdir()
    assert service.restore_backup(backup, empty_dirs).files > 0


def _rewrite(source: Path, dest: Path, mutate) -> None:
    with zipfile.ZipFile(source) as old, zipfile.ZipFile(dest, "w") as new:
        for info in old.infolist():
            data = old.read(info.filename)
            name, data = mutate(info.filename, data)
            if name is not None:
                new.writestr(name, data)


def test_tampered_and_malicious_archives(filled: dict, settings: Settings, tmp_path: Path) -> None:
    backup = service.create_backup(settings, tmp_path / "ok.zip").path

    damaged = tmp_path / "damaged.zip"
    _rewrite(backup, damaged, lambda n, d: (n, d + b"x" if n.startswith("library/") else d))
    with pytest.raises(service.BackupError, match="checksum"):
        service.verify_backup(damaged)
    with pytest.raises(service.BackupError, match="checksum"):
        service.restore_backup(damaged, tmp_path / "t1")
    assert not any((tmp_path / "t1").iterdir())  # nothing left behind

    extra = tmp_path / "extra.zip"
    _rewrite(backup, extra, lambda n, d: (n, d))
    with zipfile.ZipFile(extra, "a") as archive:
        archive.writestr("library/unbekannt.pdf", b"%PDF-")
    with pytest.raises(service.BackupError, match="does not match"):
        service.verify_backup(extra)

    def traversal(name: str, data: bytes):
        if name == "manifest.json":
            manifest = json.loads(data)
            manifest["files"].append({"path": "../evil.txt", "size": 1, "sha256": "0"})
            return name, json.dumps(manifest).encode()
        return name, data

    evil = tmp_path / "evil.zip"
    _rewrite(backup, evil, traversal)
    with zipfile.ZipFile(evil, "a") as archive:
        archive.writestr("../evil.txt", b"x")
    with pytest.raises(service.BackupError, match="invalid path"):
        service.restore_backup(evil, tmp_path / "t2")
    assert not (tmp_path / "evil.txt").exists()

    foreign = tmp_path / "foreign.zip"
    with zipfile.ZipFile(foreign, "w") as archive:
        archive.writestr("readme.txt", "kein Backup")
    with pytest.raises(service.BackupError, match="manifest"):
        service.verify_backup(foreign)
    not_zip = tmp_path / "x.zip"
    not_zip.write_bytes(b"nope")
    with pytest.raises(service.BackupError, match="ZIP"):
        service.restore_backup(not_zip, tmp_path / "t3")


def test_backup_not_into_library(settings: Settings, filled: dict) -> None:
    with pytest.raises(service.BackupError, match="library"):
        service.create_backup(settings, settings.data_dir / "library" / "b.zip")


def test_api_job_list_download_verify_delete(
    admin_client: TestClient, member_client: TestClient, filled: dict, app: FastAPI, run_jobs
) -> None:
    assert member_client.get("/api/v1/backup").status_code == 403
    assert member_client.post("/api/v1/backup").status_code == 403
    started = admin_client.post("/api/v1/backup")
    assert started.status_code == 202
    overview = admin_client.get("/api/v1/backup").json()
    assert overview["lastJob"]["status"] == "queued" and overview["backups"] == []
    run_jobs(app)
    overview = admin_client.get("/api/v1/backup").json()
    assert overview["lastJob"]["status"] == "done" and len(overview["backups"]) == 1
    name = overview["backups"][0]["name"]
    download = admin_client.get(f"/api/v1/backup/{name}")
    assert download.status_code == 200 and download.content[:2] == b"PK"
    assert member_client.get(f"/api/v1/backup/{name}").status_code == 403
    verified = admin_client.post(f"/api/v1/backup/{name}/verify").json()
    assert verified["ok"] is True and verified["files"] >= 3
    assert admin_client.get("/api/v1/backup/..%2Fapp.db").status_code == 404
    assert admin_client.get("/api/v1/backup/evil.zip").status_code == 404
    assert admin_client.delete(f"/api/v1/backup/{name}").status_code == 204
    assert admin_client.get("/api/v1/backup").json()["backups"] == []


def test_auto_backup_schedule_and_prune(
    admin_client: TestClient, filled: dict, app: FastAPI, settings: Settings, run_jobs
) -> None:
    overview = admin_client.put("/api/v1/backup/auto", json={"enabled": True, "hour": 3, "keep": 1}).json()
    assert overview["auto"] == {"enabled": True, "hour": 3, "keep": 1} and overview["nextAuto"] is not None
    for _ in range(2):
        with app.state.db.session() as session:
            job = session.scalar(select(Job).where(Job.type == AUTO_JOB, Job.status == "queued"))
            assert job is not None
            job.run_after = utcnow() - timedelta(seconds=1)
            session.commit()
        run_jobs(app)
    assert len(service.list_backups(settings)) == 1  # pruned to keep=1
    off = admin_client.put("/api/v1/backup/auto", json={"enabled": False, "hour": 3, "keep": 1}).json()
    assert off["nextAuto"] is None


def test_cli_backup_and_restore(filled: dict, settings: Settings, app: FastAPI, tmp_path: Path, capsys) -> None:
    ctx = CliContext(settings=settings, registry=app.state.registry)
    out = tmp_path / "cli"
    assert _run_backup(argparse.Namespace(out=out), ctx) == 0
    backup = next(out.glob("*.zip"))
    assert _run_restore(argparse.Namespace(path=backup, data_dir=None, verify_only=True), ctx) == 0
    assert "in Ordnung" in capsys.readouterr().out
    assert _run_restore(argparse.Namespace(path=backup, data_dir=tmp_path / "neu", verify_only=False), ctx) == 0
    assert (tmp_path / "neu" / "app.db").exists()
    assert _run_restore(argparse.Namespace(path=backup, data_dir=tmp_path / "neu", verify_only=False), ctx) == 1
    assert "abgebrochen" in capsys.readouterr().err
    assert ctx._db is None  # backup/restore never initialise the database
