"""Fixtures for imaging tests: one small synthetic study (generated once per session, never real data)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modules.imaging.synthetic import SyntheticStudy, generate_study, write_zip


@dataclass
class SyntheticFixture:
    study: SyntheticStudy
    cd: Path
    zip_path: Path

    @property
    def zip_bytes(self) -> bytes:
        return self.zip_path.read_bytes()

    @property
    def file_count(self) -> int:
        """DICOM objects (images + PR), without the DICOMDIR itself."""
        return sum(s.slices for s in self.study.series) + (1 if self.study.presentation_uid else 0)


@pytest.fixture(scope="session")
def synthetic(tmp_path_factory: pytest.TempPathFactory) -> SyntheticFixture:
    root = tmp_path_factory.mktemp("synthetic")
    study = generate_study(root / "cd", seed="pytest", size=32, slices=4)
    return SyntheticFixture(study=study, cd=root / "cd", zip_path=write_zip(root / "cd", root / "cd.zip"))


ImportFn = Callable[..., dict[str, Any]]


@pytest.fixture
def import_zip(app: FastAPI, run_jobs) -> ImportFn:
    """``import_zip(client, person_id, data)`` -> finished job (dict) after running the import job."""

    def _import(client: TestClient, person_id: str, data: bytes, name: str = "cd.zip") -> dict[str, Any]:
        response = client.post(
            "/api/v1/imaging/imports",
            data={"person_id": person_id},
            files={"files": (name, data, "application/zip")},
        )
        assert response.status_code == 202, response.text
        run_jobs(app)
        job = client.get(f"/api/v1/jobs/{response.json()['jobId']}").json()
        assert job["status"] == "done", job
        return job

    return _import


@pytest.fixture
def imported(admin_client: TestClient, person: dict, synthetic: SyntheticFixture, import_zip: ImportFn) -> dict:
    """The synthetic study imported for ``person``; returns the study detail (camelCase JSON)."""
    import_zip(admin_client, person["id"], synthetic.zip_bytes)
    studies = admin_client.get("/api/v1/imaging/studies", params={"person_id": person["id"]}).json()
    assert studies["total"] == 1
    return admin_client.get(f"/api/v1/imaging/studies/{studies['items'][0]['id']}").json()
