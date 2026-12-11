"""The DICOM import job never holds SQLite's write lock across slow work (header reads, hashing/copying,
thumbnails, removing the upload folder): uploads keep working while a CD is imported."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.modules.imaging import dicom, importer, render
from tests.helpers import other_connection_can_write


def test_import_job_holds_no_write_lock_during_slow_work(
    admin_client: TestClient,
    person: dict,
    synthetic,
    import_zip,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    probes: dict[str, list[bool]] = {"read_header": [], "copy": [], "thumbnail": [], "drop_session": []}

    def probed(name: str, original: Callable[..., Any]) -> Callable[..., Any]:
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            probes[name].append(other_connection_can_write(Path(settings.db_path)))
            return original(*args, **kwargs)

        return wrapper

    monkeypatch.setattr(dicom, "read_header", probed("read_header", dicom.read_header))
    monkeypatch.setattr(importer, "_copy_hashed", probed("copy", importer._copy_hashed))
    monkeypatch.setattr(render, "ensure_thumbnail", probed("thumbnail", render.ensure_thumbnail))
    monkeypatch.setattr(importer, "drop_session", probed("drop_session", importer.drop_session))

    job = import_zip(admin_client, person["id"], synthetic.zip_bytes)

    assert job["result"]["new_instances"] == synthetic.file_count and job["result"]["errors"] == 0
    assert len(probes["copy"]) == synthetic.file_count and probes["thumbnail"] and probes["drop_session"]
    assert {name: all(values) for name, values in probes.items()} == dict.fromkeys(probes, True)
    study = admin_client.get("/api/v1/imaging/studies", params={"person_id": person["id"]}).json()["items"][0]
    assert study["seriesCount"] == 3 and study["presentationStates"] == 1
