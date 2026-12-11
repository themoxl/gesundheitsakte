"""End to end: demo document -> AI extraction (stand-in model, ``tests/standin.py``) -> review -> apply -> module.

One app (repo catalog, migrated template database) and one stand-in server for the whole module; every case
gets its own person. The stand-in answers from ``demo/golden`` - text documents are matched by their printed
values, scans and photos by an image fingerprint - so this checks the wiring of every capture kind (schema
names, payload validation, normalise, checks, apply, module APIs), not the quality of a model.
"""

from __future__ import annotations

import json
import secrets
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import REPO_ROOT, Settings
from app.main import create_app
from tests.helpers import ORIGIN, PASSWORD, create_person
from tests.standin import MODEL, StandIn

DEMO = REPO_ROOT / "demo"
MIME = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg"}


def _golden(file: str) -> dict[str, Any]:
    return json.loads((DEMO / "golden" / f"{Path(file).name}.json").read_text(encoding="utf-8"))


def _target(file: str, module: str) -> dict[str, Any]:
    return next(t for t in _golden(file)["targets"] if t["module"] == module)


@pytest.fixture(scope="module")
def standin() -> Iterator[StandIn]:
    with StandIn() as server:
        yield server


@pytest.fixture(scope="module")
def e2e_app(tmp_path_factory: pytest.TempPathFactory, migrated_db_template: Path | None) -> FastAPI:
    root = tmp_path_factory.mktemp("e2e")
    (root / "data").mkdir()
    if migrated_db_template is not None:
        shutil.copyfile(migrated_db_template, root / "data" / "app.db")
    settings = Settings(
        data_dir=root / "data",
        worker_enabled=False,
        catalog_dir=REPO_ROOT / "catalog",
        frontend_dist=root / "no-frontend",
        secret_key=secrets.token_hex(32),
    )
    return create_app(settings)


@pytest.fixture(scope="module")
def e2e(e2e_app: FastAPI, standin: StandIn) -> Iterator[TestClient]:
    with TestClient(e2e_app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        assert client.post("/api/v1/auth/setup", json={"username": "admin", "password": PASSWORD}).status_code == 201
        provider = client.post(
            "/api/v1/ai/providers",
            json={
                "name": "Stand-in",
                "kind": "openai_compatible",
                "baseUrl": standin.base_url,
                "model": MODEL,
                "supportsVision": True,
                "isDefault": True,
            },
        )
        assert provider.status_code == 201, provider.text
        assert provider.json()["isLocal"] is True  # loopback = local: no egress preview needed
        yield client


def _upload(client: TestClient, app: FastAPI, person_id: str, file: str) -> dict[str, Any]:
    path = DEMO / file
    with path.open("rb") as handle:
        response = client.post(
            "/api/v1/documents",
            data={"person_id": person_id, "kind": _golden(file)["documentKind"]},
            files={"file": (path.name, handle, MIME[path.suffix])},
        )
    assert response.status_code in (200, 201), response.text
    document_id = response.json()["document"]["id"]
    app.state.job_runner.run_until_idle()
    document = client.get(f"/api/v1/documents/{document_id}").json()
    assert document["status"] == "ready"
    return document


def _extract(client: TestClient, app: FastAPI, document_id: str, kind: str) -> dict[str, Any]:
    response = client.post("/api/v1/capture/extract", json={"documentId": document_id, "kind": kind})
    assert response.status_code in (200, 201, 202), response.text
    app.state.job_runner.run_until_idle()
    capture = client.get(f"/api/v1/capture/{response.json()['id']}").json()
    assert capture["status"] == "review", capture.get("error")
    return capture


def _items(client: TestClient, path: str, person_id: str) -> list[dict[str, Any]]:
    response = client.get(path, params={"person_id": person_id, "limit": 500})
    assert response.status_code == 200, response.text
    return response.json()["items"]


def _not_in_text(capture: dict[str, Any]) -> list[str]:
    return [c["item"] for c in capture["checks"] if c["rule"] in ("value_in_text", "verbatim") and c["status"] != "ok"]


CASES = [
    # file, capture kind, strategy, module list endpoint
    pytest.param("documents/labor-klassisch.pdf", "labs.lab_report", "text", id="labs-classic"),
    pytest.param("documents/labor-kumulativ.pdf", "labs.lab_report", "text", id="labs-cumulative"),
    pytest.param("documents/labor-scan.pdf", "labs.lab_report", "vision", id="labs-scan"),
    pytest.param("documents/arztbrief-hausarzt.pdf", "conditions.arztbrief", "text", id="conditions-arztbrief"),
    pytest.param("documents/allergiepass.jpg", "allergies.allergiepass", "vision", id="allergies-pass"),
    pytest.param("documents/impfbuch-seite.jpg", "immunizations.impfbuch_page", "vision", id="immunizations-page"),
    pytest.param("documents/mrt-befund-knie.pdf", "procedures.befund", "text", id="procedures-befund"),
    pytest.param("documents/medikationsplan.pdf", "medications.plan_photo", "text", id="medications-plan"),
    pytest.param("documents/packung-otc-code39.png", "pharmacy.package_photo", "vision", id="pharmacy-otc"),
    pytest.param("documents/packung-rx-datamatrix.png", "pharmacy.package_photo", "vision", id="pharmacy-rx"),
]


@pytest.mark.parametrize(("file", "kind", "strategy"), CASES)
def test_capture_end_to_end(
    e2e: TestClient, e2e_app: FastAPI, standin: StandIn, file: str, kind: str, strategy: str
) -> None:
    person = create_person(e2e, f"E2E {Path(file).stem}")
    document = _upload(e2e, e2e_app, person["id"], file)
    assert document["textSource"] == ("text_layer" if strategy == "text" else "none")  # no OCR installed in tests
    capture = _extract(e2e, e2e_app, document["id"], kind)
    # The stand-in reads images, so the page images always go along (with the page text where there is one);
    # ``strategy`` says how the stand-in recognised the document: by its printed values or by its page image.
    assert capture["method"] == "vision" and capture["model"] == MODEL
    assert standin.log[-1] == {"kind": kind, "file": file, "strategy": strategy}
    module = kind.split(".", 1)[0]
    target = _target(file, module)

    applied = e2e.post(f"/api/v1/capture/{capture['id']}/apply")
    assert applied.status_code == 200, applied.text
    assert applied.json()["status"] == "applied" and applied.json()["appliedRefs"]
    pid = person["id"]

    if module == "labs":
        values = _items(e2e, "/api/v1/labs/values", pid)
        assert len(values) == len(target["items"])
        assert all(v["source"] == "document" and v["documentId"] == document["id"] for v in values)
        if strategy == "text":  # printed values only: no false "nicht im Text" hints (codes, units, "document")
            leaves = {item.rsplit("/", 1)[-1] for item in _not_in_text(capture)}
            assert leaves <= {"raw_reference"}  # cumulative: "D0,70 – 1,20" (watermark letter glued to the range)
    elif module == "conditions":
        rows = _items(e2e, "/api/v1/conditions", pid)
        status = {r["icd10Code"].split()[0]: r["status"] for r in rows if r.get("icd10Code")}
        assert len(rows) == 4 and status.get("I10.90") == "active" and status.get("E55.9") == "suspected"
        assert _not_in_text(capture) == []
    elif module == "allergies":
        rows = _items(e2e, "/api/v1/allergies", pid)
        assert sorted(r["substance"] for r in rows) == sorted(i["substance"] for i in target["items"])
    elif module == "immunizations":
        rows = _items(e2e, "/api/v1/immunizations", pid)
        assert len(rows) == len(target["items"])
        assert {r["batch"] for r in rows} == {i["batch"] for i in target["items"]}
    elif module == "procedures":
        rows = _items(e2e, "/api/v1/procedures", pid)
        assert len(rows) == 1 and rows[0]["kind"] == "mri" and rows[0]["performedOn"] == "2026-06-18"
    elif module == "medications":
        rows = _items(e2e, "/api/v1/medications/medications", pid)
        assert len(rows) == len(target["items"])
    elif module == "pharmacy":
        rows = _items(e2e, "/api/v1/pharmacy/items", pid)
        fields = target["fields"]
        assert len(rows) == 1 and rows[0]["pzn"] == fields["pzn"] and rows[0]["batch"] == fields["batch"]
        assert rows[0]["expiry"].startswith(fields["expiry"])  # "2028-03" (month, printed) / "2029-05-31"
    else:  # pragma: no cover - every module above
        pytest.fail(module)


def test_bmp_barcode_path(e2e: TestClient) -> None:
    """``medications.bmp`` comes from the scanned DataMatrix (no AI): parse -> capture -> apply."""
    golden = _golden("documents/medikationsplan.pdf")
    person = create_person(e2e, "E2E BMP")
    parsed = e2e.post(
        "/api/v1/medications/bmp/parse",
        json={"codes": [{"text": golden["barcodes"][0]["payload"]}], "personId": person["id"], "createCapture": True},
    )
    assert parsed.status_code == 200, parsed.text
    capture = e2e.get(f"/api/v1/capture/{parsed.json()['captureId']}").json()
    assert capture["kind"] == "medications.bmp" and capture["method"] == "barcode" and capture["status"] == "review"
    applied = e2e.post(f"/api/v1/capture/{capture['id']}/apply")
    assert applied.status_code == 200, applied.text
    rows = _items(e2e, "/api/v1/medications/medications", person["id"])
    expected = _target("documents/medikationsplan.pdf", "medications")["items"]
    assert len(rows) == len(expected)


def test_package_code_scan(e2e: TestClient) -> None:
    """The pack's securPharm DataMatrix is read by the scanner (no AI): PZN, batch, expiry and serial."""
    golden = _golden("documents/packung-rx-datamatrix.png")
    scan = e2e.post("/api/v1/pharmacy/scan/parse", json={"raw": golden["barcodes"][0]["payload"]})
    assert scan.status_code == 200, scan.text
    suggestion = scan.json()["suggestion"]
    fields = golden["targets"][0]["fields"]
    assert (suggestion["pzn"], suggestion["batch"], suggestion["serial"]) == (
        fields["pzn"],
        fields["batch"],
        fields["serial"],
    )
    assert suggestion["expiry"] == fields["expiry"]


def test_eval_harness_scores_the_standin_fully(e2e: TestClient, e2e_app: FastAPI) -> None:
    """``app eval`` logic on the demo set: with answers built from the golden files, every scored field must count
    as correct - otherwise ``evals/mapping.yaml`` or a golden ``captureKinds`` hint no longer fits the schemas."""
    from app.modules.demo.evals.extractors import ApiExtractor
    from app.modules.demo.evals.golden import load_cases
    from app.modules.demo.evals.mapping import load_mapping
    from app.modules.demo.evals.runner import run_cases
    from app.modules.demo.paths import demo_dir, evals_dir

    cases = load_cases(demo_dir()).cases
    persons = {key: create_person(e2e, f"Eval {key}")["id"] for key in sorted({c.person for c in cases if c.person})}
    extractor = ApiExtractor(e2e, persons, run_jobs=e2e_app.state.job_runner.run_until_idle, timeout=60)
    run = run_cases(cases, extractor, load_mapping(evals_dir() / "mapping.yaml"), set_name="demo")
    statuses = {r.prediction.status for c in run.results for r in c.targets}
    assert statuses <= {"ok", "no_schema"}  # no_schema: medications listed in a letter (no capture kind for that)
    overall = run.overall
    assert run.scored >= 10 and overall.correct > 300
    assert (overall.wrong, overall.missing, overall.extra) == (0, 0, 0)
