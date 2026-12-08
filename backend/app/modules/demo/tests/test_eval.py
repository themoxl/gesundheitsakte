"""``app eval``: normalisation, scoring with a fake provider, runner/report, API client, CLI safety."""

from __future__ import annotations

import copy
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from app.config import REPO_ROOT
from app.modules.demo.evals import cli as eval_cli
from app.modules.demo.evals.extractors import ApiExtractor, Prediction, ReplayExtractor, inprocess_client
from app.modules.demo.evals.golden import EvalCase, Target, load_cases
from app.modules.demo.evals.mapping import (
    KindMapping,
    Mapping,
    iter_items,
    load_mapping,
    schema_keys,
)
from app.modules.demo.evals.normalize import parse_date, parse_number, parse_range, values_equal
from app.modules.demo.evals.report import render_table, to_json
from app.modules.demo.evals.runner import resolve_capture_kind, run_cases
from app.modules.demo.evals.scoring import score_target
from app.modules.demo.paths import demo_dir

MAPPING = load_mapping(REPO_ROOT / "evals" / "mapping.yaml")


# --- normalisation ---------------------------------------------------------------------------------
def test_number_date_range_parsing() -> None:
    assert parse_number("13,1") == ("", 13.1)
    assert parse_number("< 0,6") == ("<", 0.6) and parse_number(">90") == (">", 90.0)
    assert parse_number(4.52) == ("", 4.52) and parse_number("1-0-0-0") is None and parse_number(True) is None
    assert parse_range("12,0 – 15,4") == (12.0, 15.4) and parse_range("< 5,7") is None
    assert parse_date("12.03.2026") == "2026-03-12" == parse_date("2026-03-12T08:15:00Z")
    assert parse_date("2019-05") == "2019-05" == parse_date("05/2019")
    assert parse_date("I10.90") is None and parse_date("31.02.2026") is None


@pytest.mark.parametrize(
    ("expected", "predicted", "mode", "equal"),
    [
        ("13,1", 13.1, "exact", True),
        ("13,1", "13.10", "exact", True),
        ("13,1", "13,2", "exact", False),
        ("< 0,6", "<0.6", "exact", True),
        ("< 0,6", "0.6", "exact", False),
        ("> 90", ">90", "exact", True),
        ("12,0 – 15,4", "12.0-15.4", "exact", True),
        ("12,0 – 15,4", "12-16", "exact", False),
        ("2026-03-12", "12.03.2026", "exact", True),
        ("2028-03", "2028-03-31", "exact", True),
        ("Tsd/µl", "tsd/ul", "unit", True),
        ("mm[Hg]", "mmHg", "unit", True),
        ("g/dl", "mg/dl", "unit", False),
        ("Hämoglobin", "HÄMOGLOBIN", "exact", True),
        ("I10.90", "i10.90", "exact", True),
        (["Masern", "Mumps"], "Mumps, Masern", "exact", True),
        (["Masern", "Mumps"], ["Masern"], "exact", False),
        (True, "ja", "exact", True),
        ("Kniegelenk rechts", "rechtes Kniegelenk", "fuzzy", True),
        ("Kniegelenk rechts", "Schultergelenk links", "fuzzy", False),
        ("", None, "exact", True),
        ("H", "", "exact", False),
    ],
)
def test_values_equal(expected: Any, predicted: Any, mode: str, equal: bool) -> None:
    assert values_equal(expected, predicted, mode) is equal


# --- scoring ---------------------------------------------------------------------------------------
def lab_target() -> Target:
    data = json.loads((demo_dir() / "golden" / "labor-klassisch.pdf.json").read_text(encoding="utf-8"))
    return Target.from_json(data["targets"][0])


def lab_payload(target: Target) -> dict[str, Any]:
    """What a perfect labs schema could return (snake_case, decimal points, numbers)."""
    items = []
    for item in target.items:
        number = parse_number(item["value"])
        value: Any = (
            item["value"].replace(",", ".") if number and number[0] else (number[1] if number else item["value"])
        )
        items.append(
            {
                "raw_name": item["name"],
                "raw_value": value,
                "raw_unit": item["unit"].replace("µ", "u"),
                "raw_reference": item["reference"].replace(",", ".").replace("–", "-"),
                "lab_flag": item["flag"] or None,
            }
        )
    return {
        "collected_at": "2026-03-12T08:15:00Z",
        "report_date": "13.03.2026",
        "lab_name": target.fields["labName"],
        "items": items,
    }


def labs_mapping() -> KindMapping:
    return MAPPING.for_kind("labs.lab_report", "labs")


def test_perfect_payload_scores_one() -> None:
    target = lab_target()
    score = score_target(target, lab_payload(target), labs_mapping())
    counts = score.counts
    assert counts.matched_items == counts.golden_items == counts.predicted_items == 23
    assert counts.precision == counts.recall == 1.0
    assert counts.value_accuracy == counts.unit_accuracy == 1.0
    assert counts.wrong == counts.missing == counts.extra == 0


def test_dropped_wrong_and_extra_items_are_counted() -> None:
    target = lab_target()
    payload = lab_payload(target)
    payload["items"].pop(0)  # Leukozyten missing
    payload["items"][1]["raw_value"] = 99.9  # Hämoglobin wrong (indices shifted by the pop)
    payload["items"][2]["raw_unit"] = "kg"  # Hämatokrit unit wrong
    payload["items"].append({"raw_name": "Erfundener Wert", "raw_value": 1, "raw_unit": "U/l"})  # hallucinated
    del payload["lab_name"]
    counts = score_target(target, payload, labs_mapping()).counts
    assert counts.golden_items == 23 and counts.predicted_items == 23 and counts.matched_items == 22
    assert counts.item_recall == pytest.approx(22 / 23) and counts.item_precision == pytest.approx(22 / 23)
    assert counts.value_correct == 21 and counts.value_total == 22
    assert counts.unit_correct == 21
    assert counts.extra == 3  # name, value, unit of the invented entry
    assert counts.missing == 4 + 1  # Leukozyten name/value/unit/reference + labName
    assert counts.precision is not None and counts.precision < 1 and counts.recall is not None and counts.recall < 1


def test_empty_payload_has_zero_recall() -> None:
    target = lab_target()
    counts = score_target(target, None, labs_mapping()).counts
    assert counts.recall == 0.0 and counts.precision is None and counts.matched_items == 0


def test_nested_cumulative_items_inherit_the_date() -> None:
    data = json.loads((demo_dir() / "golden" / "labor-kumulativ.pdf.json").read_text(encoding="utf-8"))
    target = Target.from_json(data["targets"][0])
    by_date: dict[str, list[dict[str, Any]]] = {}
    for item in target.items:
        by_date.setdefault(item["date"], []).append(
            {
                "name": item["name"],
                "value": item["value"],
                "unit": item["unit"],
                "reference": item["reference"],
                "flag": item["flag"],
            }
        )
    payload = {
        "lab_name": target.fields["labName"],
        "report_date": target.fields["reportDate"],
        "reports": [{"collected_at": d, "results": rows} for d, rows in by_date.items()],
    }
    mapping = Mapping(kinds={"x": KindMapping(items=["reports", "results"], fields={})}).for_kind("x")
    assert len(list(iter_items(payload, mapping.items))) == len(target.items)
    counts = score_target(target, payload, mapping).counts
    assert counts.matched_items == len(target.items) and counts.recall == 1.0 and counts.precision == 1.0


def test_unsupported_fields_are_excluded() -> None:
    target = lab_target()
    payload = lab_payload(target)
    for item in payload["items"]:
        del item["raw_reference"]
    schema = {
        "properties": {
            "items": {"type": "array", "items": {"$ref": "#/$defs/Item"}},
            "collected_at": {},
            "lab_name": {},
            "report_date": {},
        },
        "$defs": {"Item": {"properties": {"raw_name": {}, "raw_value": {}, "raw_unit": {}, "lab_flag": {}}}},
    }
    keys = schema_keys(schema)
    assert keys is not None and {"items", "rawname", "labflag"} <= keys
    score = score_target(target, payload, labs_mapping(), keys)
    assert score.unsupported_fields == ["reference"]
    assert score.counts.recall == 1.0 and score.counts.unsupported == 23


def test_mapping_yaml_extends_defaults(tmp_path: Path) -> None:
    path = tmp_path / "mapping.yaml"
    path.write_text("kinds:\n  labs.lab_report:\n    items: [werte]\n    fields:\n      value: [messwert]\n", "utf-8")
    mapping = load_mapping(path).for_kind("labs.lab_report", "labs")
    assert mapping.items[0] == "werte" and mapping.aliases("value")[0] == "messwert"
    assert "raw_value" in mapping.aliases("value")  # built-in aliases stay
    assert load_mapping(REPO_ROOT / "evals" / "mapping.yaml").for_kind(None, "labs").items[0] == "items"


# --- runner + report with a fake provider -----------------------------------------------------------
class EchoExtractor:
    """Fake provider: returns the golden values in a generic payload, optionally perturbed."""

    name = "fake"

    def __init__(self, drop_last: bool = False) -> None:
        self.drop_last = drop_last
        self.calls: list[tuple[str, str]] = []

    def schemas(self) -> list[dict[str, Any]] | None:
        return None

    def extract(self, case: EvalCase, target: Target, capture_kind: str) -> Prediction:
        self.calls.append((case.case_id, capture_kind))
        items = copy.deepcopy(target.items)
        if self.drop_last and items:
            items.pop()
        payload = {**copy.deepcopy(target.fields), "items": items}
        return Prediction("ok", capture_kind, payload=payload, method="fake", model="echo-1", duration_ms=5)


def test_run_cases_with_fake_provider() -> None:
    case_set = load_cases(demo_dir())
    assert len(case_set.cases) == 10 and len(case_set.skipped) == 4  # imports have no capture targets
    extractor = EchoExtractor()
    run = run_cases(case_set.cases, extractor, MAPPING, set_name="demo")
    assert run.overall.precision == 1.0 and run.overall.recall == 1.0
    assert ("labor-klassisch.pdf", "labs.lab_report") in extractor.calls
    assert set(run.counts(lambda r: r.case.document_kind)) >= {"lab_report", "letter", "medication_plan", "photo"}
    table = render_table(run)
    assert "GESAMT" in table and "100.0%" in table and "Hämoglobin" not in table  # numbers only
    report = to_json(run, include_values=False)
    assert report["summary"]["overall"]["recall"] == 1.0 and report["models"] == ["echo-1"]
    assert all("expected" not in f for d in report["documents"] for t in d["targets"] for f in t["fields"])

    worse = run_cases(case_set.cases, EchoExtractor(drop_last=True), MAPPING, set_name="demo")
    recall = worse.overall.recall
    assert recall is not None and recall < 1.0 and worse.overall.precision == 1.0
    assert "erwartet=" in render_table(worse, show_values=True)


def test_resolve_capture_kind_prefers_hints_then_module() -> None:
    case = load_cases(demo_dir(), only="arztbrief-*").cases[0]
    diagnoses = case.targets[0]
    schemas = [
        {"kind": "conditions.from_letter", "module": "conditions", "documentKinds": ["letter"]},
        {"kind": "conditions.manual", "module": "conditions", "documentKinds": []},
        {"kind": "labs.lab_report", "module": "labs", "documentKinds": ["lab_report"]},
    ]
    assert resolve_capture_kind(diagnoses, case, schemas)["kind"] == "conditions.from_letter"  # type: ignore[index]
    schemas.append({"kind": "conditions.arztbrief", "module": "conditions", "documentKinds": ["letter"]})
    assert resolve_capture_kind(diagnoses, case, schemas)["kind"] == "conditions.arztbrief"  # type: ignore[index]
    assert resolve_capture_kind(case.targets[1], case, schemas) is None  # no medications schema
    assert resolve_capture_kind(diagnoses, case, None) == {"kind": "conditions.arztbrief"}


# --- API client ------------------------------------------------------------------------------------
def fake_api(payload: dict[str, Any], *, extract_status: int = 202) -> httpx.MockTransport:
    state = {"polls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/v1/capture/schemas":
            return httpx.Response(
                200,
                json=[{"kind": "labs.lab_report", "module": "labs", "documentKinds": ["lab_report"], "jsonSchema": {}}],
            )
        if path == "/api/v1/documents" and request.method == "POST":
            assert b'name="person_id"' in request.content and b"labor-klassisch.pdf" in request.content
            return httpx.Response(201, json={"document": {"id": "d1"}, "duplicate": False})
        if path == "/api/v1/documents/d1":
            return httpx.Response(200, json={"id": "d1", "status": "ready", "textSource": "text_layer"})
        if path == "/api/v1/capture/extract":
            assert json.loads(request.content) == {"documentId": "d1", "kind": "labs.lab_report"}
            if extract_status == 501:
                return httpx.Response(501, json={"detail": {"code": "not_implemented", "message": "x"}})
            return httpx.Response(202, json={"id": "c1", "status": "extracting"})
        if path == "/api/v1/capture/c1":
            state["polls"] += 1
            if state["polls"] < 2:
                return httpx.Response(200, json={"id": "c1", "status": "extracting"})
            return httpx.Response(
                200, json={"id": "c1", "status": "review", "payload": payload, "method": "llm", "model": "lokal-7b"}
            )
        return httpx.Response(404, json={"detail": {"code": "not_found"}})

    return httpx.MockTransport(handler)


def test_api_extractor_polls_until_review() -> None:
    target = lab_target()
    case = load_cases(demo_dir(), only="labor-klassisch.pdf").cases[0]
    client = httpx.Client(transport=fake_api(lab_payload(target)), base_url="http://test")
    extractor = ApiExtractor(client, {"mara": "p1"}, run_jobs=lambda: None, timeout=5)
    run = run_cases([case], extractor, MAPPING, set_name="demo")
    prediction = run.results[0].targets[0].prediction
    assert prediction.status == "ok" and prediction.model == "lokal-7b" and prediction.text_source == "text_layer"
    assert run.overall.recall == 1.0


def test_api_extractor_reports_501(tmp_path: Path) -> None:
    case_set = load_cases(demo_dir(), only="labor-*")
    client = httpx.Client(transport=fake_api({}, extract_status=501), base_url="http://test")
    extractor = ApiExtractor(client, default_person_id="p1", run_jobs=lambda: None, timeout=5)
    run = run_cases(case_set.cases, extractor, MAPPING, set_name="demo")
    assert run.not_implemented and run.scored == 0 and len(run.results) == 3
    assert "501" in render_table(run)


def test_inprocess_client_uploads_into_a_temporary_data_dir() -> None:
    case = load_cases(demo_dir(), only="labor-klassisch.pdf").cases[0]
    with inprocess_client(persons=["mara"]) as (client, person_ids, run_jobs):
        assert set(person_ids) == {"mara"}
        extractor = ApiExtractor(client, person_ids, run_jobs=run_jobs, timeout=30)
        document_id, text_source = extractor.document(case)
        assert document_id and text_source == "text_layer"
        assert isinstance(extractor.schemas(), list)


# --- CLI -------------------------------------------------------------------------------------------
def cli_args(**overrides: Any) -> SimpleNamespace:
    values: dict[str, Any] = {
        "set": "demo",
        "dir": None,
        "provider": "replay",
        "url": "http://127.0.0.1:8000",
        "username": "admin",
        "password_stdin": False,
        "person_id": None,
        "settings_json": None,
        "replay": None,
        "only": None,
        "kind": None,
        "out": None,
        "no_values": False,
        "show_values": False,
        "timeout": 5.0,
        "fail_under": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_cli_replay_scores_saved_predictions(tmp_path: Path) -> None:
    case_set = load_cases(demo_dir())
    run = run_cases(case_set.cases, EchoExtractor(), MAPPING, set_name="demo")
    saved = tmp_path / "first"
    eval_cli.write_results(run, saved, include_values=True)
    assert (saved / "predictions" / "labor-klassisch.pdf" / "lab_values.json").is_file()
    assert ReplayExtractor(saved).extract(case_set.cases[0], case_set.cases[0].targets[0], "x").status == "ok"

    out = tmp_path / "second"
    stdout, stderr = io.StringIO(), io.StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        code = eval_cli.run(cli_args(replay=saved, out=out, fail_under=0.99), None)  # type: ignore[arg-type]
    assert code == 0, stderr.getvalue()
    report = json.loads((out / "report.json").read_text("utf-8"))
    assert report["summary"]["overall"]["f1"] == 1.0 and report["provider"] == "replay"


def test_cli_refuses_private_set_or_output_inside_repo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    stderr = io.StringIO()
    monkeypatch.setenv("PRIVATE_EVAL_DIR", str(REPO_ROOT / "demo"))
    with redirect_stderr(stderr):
        assert eval_cli.run(cli_args(set="private"), None) == 2  # type: ignore[arg-type]
        assert eval_cli.run(cli_args(out=REPO_ROOT / "evals" / "out"), None) == 2  # type: ignore[arg-type]
    assert not (REPO_ROOT / "evals" / "out").exists()
    monkeypatch.delenv("PRIVATE_EVAL_DIR")
    with redirect_stderr(stderr):
        assert eval_cli.run(cli_args(set="private"), None) == 2  # type: ignore[arg-type]
    assert "PRIVATE_EVAL_DIR" in stderr.getvalue()


def test_cli_private_set_layout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A private set uses the same layout; results go to PRIVATE_EVAL_DIR/_results, values never printed."""
    private = tmp_path / "privat"
    (private / "golden").mkdir(parents=True)
    source = demo_dir() / "documents" / "labor-klassisch.pdf"
    (private / "befund.pdf").write_bytes(source.read_bytes())
    golden = json.loads((demo_dir() / "golden" / "labor-klassisch.pdf.json").read_text("utf-8"))
    golden["file"] = "befund.pdf"
    (private / "golden" / "befund.pdf.json").write_text(json.dumps(golden), "utf-8")
    saved = tmp_path / "saved"
    case_set = load_cases(private)
    eval_cli.write_results(
        run_cases(case_set.cases, EchoExtractor(), MAPPING, set_name="private"), saved, include_values=True
    )
    monkeypatch.setenv("PRIVATE_EVAL_DIR", str(private))
    stdout, stderr = io.StringIO(), io.StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        code = eval_cli.run(cli_args(set="private", replay=saved, show_values=True), None)  # type: ignore[arg-type]
    assert code == 0
    assert "Hämoglobin" not in stdout.getvalue() and "erwartet=" not in stdout.getvalue()
    assert "nur für den Demo-Satz" in stderr.getvalue()
    reports = list((private / "_results").glob("*/report.json"))
    assert len(reports) == 1


def test_alias_syntax_index_join_regex() -> None:
    from app.modules.demo.evals.mapping import get_path, supported

    item = {"name": "Ramipril DEMO 5 mg", "ingredients": [{"name": "Ramipril"}], "quantity": 20.0, "unit": "Stück"}
    assert get_path(item, "ingredients.0.name") == "Ramipril"
    assert get_path(item, "ingredients.3.name") is None
    assert get_path(item, "quantity+unit") == "20 Stück"
    assert get_path({"icd10_code": "I10.90 G"}, r"icd10_code|^(\S+)") == "I10.90"
    assert get_path({"icd10_code": "I10.90 G"}, r"icd10_code|\s([GVAZ])\b") == "G"
    assert get_path({"icd10_code": "I10.90"}, r"icd10_code|\s([GVAZ])\b") is None
    assert supported(["quantity+unit"], {"quantity", "unit"}) and not supported(["quantity+unit"], {"quantity"})
    assert supported([r"icd10code|^(\S+)"], {"icd10code"})


def test_header_fields_need_a_top_level_property() -> None:
    from app.modules.demo.evals.mapping import header_schema_keys

    schema = {
        "properties": {"printed_at": {"type": "string"}, "items": {"type": "array", "items": {"$ref": "#/$defs/I"}}},
        "$defs": {"I": {"properties": {"name": {"type": "string"}}}},
    }
    target = Target(id="plan", module="medications", fields={"patientName": "Demo"}, items=[])
    score = score_target(
        target, {"items": [{"name": "x"}]}, MAPPING.for_kind(None), schema_keys(schema), header_schema_keys(schema)
    )
    assert score.unsupported_fields == ["patientName"] and score.counts.missing == 0  # item "name" is no header
    assert header_schema_keys(schema) == {"printedat", "items"}
