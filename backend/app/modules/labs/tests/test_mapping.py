"""Mapping printed lab lines to catalog codes by name AND unit (repo catalog, synthetic values only).

Covers names printed for several codes (electrophoresis fractions in % and g/dl, HbA1c in % and mmol/mol),
specific names that must not fall back to the general code (RBC folate), unit spellings from German reports,
learned aliases and review corrections (``code_source="user"``)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.observations.models import CodeAlias
from app.core.observations.service import add_user_alias, normalize_unit, resolve_codes
from app.modules.labs.service import PreparedValue, lab_codes, prepare_value

KIND = "labs.lab_report"
FRACTIONS = [
    ("Alpha-1-Globulin", "alpha1"),
    ("Alpha-2-Globulin", "alpha2"),
    ("Beta-Globulin", "beta"),
    ("Gamma-Globulin", "gamma"),
]
RBC_FOLATE_NAMES = [
    "Folsäure (Erythrozyten)",
    "Folsäure in Erythrozyten",
    "Folsäure (Ery)",
    "Folsäure i. Ery.",
    "Erythrozyten-Folsäure",
    "Ery-Folsäure",
    "Folat (Erythrozyten)",
    "RBC folate",
    "Folate (red blood cells)",
]


@pytest.fixture
def session(labs_client: TestClient, labs_app: FastAPI) -> Iterator[Session]:
    """A database session after startup (the repo catalog is loaded)."""
    with labs_app.state.db.session() as db_session:
        yield db_session


def prepare(session: Session, name: str, value: str, unit: str | None, reference: str | None = None, **kw):
    return prepare_value(session, lab_codes(session), raw_name=name, value=value, unit=unit, reference=reference, **kw)


def assert_mapped(prepared: PreparedValue, code: str, unit: str | None) -> None:
    assert (prepared.code, prepared.unit) == (code, unit)
    assert prepared.code_source == "catalog"


# --- unit spellings -------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("raw", "ucum"),
    [
        ("pg/Ery", "pg"),
        ("pg/Zelle", "pg"),
        ("Mill/µl", "10*6/uL"),
        ("Mio/µl", "10*6/uL"),
        ("T/µl", "10*3/uL"),
        ("Tsd/µl", "10*3/uL"),
        ("Vol%", "%"),
        ("ml/min/1,73m2KOF", "mL/min/{1.73_m2}"),
        ("ml/min/1,73m²", "mL/min/{1.73_m2}"),
        ("ml/min/1.73m2", "mL/min/{1.73_m2}"),
        ("ng/ml Ery", "ng/mL"),
        ("mmol/mol Hb", "mmol/mol"),
        ("T/l", "10*12/L"),  # exact spelling: tera per litre stays
    ],
)
def test_unit_spellings(session: Session, raw: str, ucum: str) -> None:
    assert normalize_unit(session, raw) == ucum


# --- RBC folate -----------------------------------------------------------------------------------
@pytest.mark.parametrize("name", RBC_FOLATE_NAMES)
@pytest.mark.parametrize("unit", ["ng/ml Ery", "ng/ml", None])
def test_rbc_folate_never_maps_to_serum_folate(session: Session, name: str, unit: str | None) -> None:
    assert [m.code_id for m in resolve_codes(session, name, "laboratory")] == ["folate_rbc"]
    prepared = prepare(session, name, "512", unit, "> 200 ng/ml Ery")
    assert prepared.code == "folate_rbc"
    if unit:
        assert prepared.unit == "ng/mL" and prepared.unit_ok is True and prepared.canonical() == 512


def test_rbc_folate_reference_and_serum_folate(session: Session) -> None:
    prepared = prepare(session, "Folsäure (Erythrozyten)", "480", "ng/ml Ery", "250 - 800")
    assert_mapped(prepared, "folate_rbc", "ng/mL")
    assert prepared.ref is not None and (prepared.ref.low, prepared.ref.high) == (250, 800)
    assert prepared.parsed.value_num == 480  # plausible for RBC folate (would be implausible for serum)
    assert_mapped(prepare(session, "Folsäure", "7,5", "ng/ml"), "folate", "ng/mL")
    assert_mapped(prepare(session, "Folsäure im Serum", "7,5", "ng/ml"), "folate", "ng/mL")


# --- electrophoresis: same name in % and in g/dl --------------------------------------------------
@pytest.mark.parametrize(("name", "slug"), FRACTIONS)
def test_globulins_by_unit(session: Session, name: str, slug: str) -> None:
    assert [m.code_id for m in resolve_codes(session, name, "laboratory")] == [f"{slug}_pct", f"{slug}_abs"]
    pct = prepare(session, name, "11,2", "%", "8,0 - 13,5")
    assert_mapped(pct, f"{slug}_pct", "%")
    absolute = prepare(session, name, "0,81", "g/dl", "0,5 - 1,0")
    assert_mapped(absolute, f"{slug}_abs", "g/dL")
    assert absolute.unit_ok is True and absolute.canonical() == pytest.approx(0.81)
    per_litre = prepare(session, name, "8,1", "g/l")  # convertible -> absolute code, canonical g/dL
    assert_mapped(per_litre, f"{slug}_abs", "g/L")
    assert per_litre.canonical() == pytest.approx(0.81)
    # without a unit, or with one that fits neither code, the first code wins as before
    assert prepare(session, name, "11,2", None).code == f"{slug}_pct"
    unfit = prepare(session, name, "11,2", "mmol/l")
    assert unfit.code == f"{slug}_pct" and unfit.unit_ok is False


def test_albumin_in_percent_and_concentration(session: Session) -> None:
    assert_mapped(prepare(session, "Albumin", "60,1", "%"), "albumin_pct", "%")
    assert_mapped(prepare(session, "Albumin", "4,3", "g/dl"), "albumin", "g/dL")
    assert_mapped(prepare(session, "Albumin", "43", "g/l"), "albumin", "g/L")


# --- HbA1c in IFCC units ---------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["HbA1c", "HB-A1", "HbA1c (IFCC)", "Hb A1c", "HbA1c IFCC"])
@pytest.mark.parametrize("unit", ["mmol/mol", "mmol/mol Hb"])
def test_hba1c_ifcc_by_unit(session: Session, name: str, unit: str) -> None:
    prepared = prepare(session, name, "38", unit, "bis 42")
    assert_mapped(prepared, "hba1c_ifcc", "mmol/mol")
    assert prepared.canonical() == 38 and prepared.unit_ok is True
    assert prepared.ref is not None and prepared.ref.high == 42


def test_hba1c_percent_stays(session: Session) -> None:
    assert_mapped(prepare(session, "HbA1c", "5,6", "%", "4,0 - 5,6"), "hba1c", "%")
    assert_mapped(prepare(session, "HB-A1", "5,6", "%"), "hba1c", "%")
    assert_mapped(prepare(session, "HbA1c (NGSP)", "5,6", "%"), "hba1c", "%")
    assert prepare(session, "HbA1c", "5,6", None).code == "hba1c"  # no unit -> first code as before
    # "(IFCC)" only belongs to the IFCC code; printed in % it is converted there
    odd = prepare(session, "HbA1c (IFCC)", "5,6", "%")
    assert odd.code == "hba1c_ifcc" and odd.canonical() == pytest.approx(37.7, abs=0.1)


# --- corrections and learned aliases --------------------------------------------------------------
def test_user_corrections_are_kept(session: Session) -> None:
    kept = prepare(session, "Gamma-Globulin", "1,05", "g/dl", code="gamma_pct", code_source="user")
    assert (kept.code, kept.code_source, kept.unit) == ("gamma_pct", "user", "g/dL")
    assert kept.unit_ok is False  # shown as a unit warning, never remapped
    hba1c = prepare(session, "HbA1c", "42", "mmol/mol", code="hba1c", code_source="user")
    assert hba1c.code == "hba1c" and hba1c.canonical() == pytest.approx(5.99, abs=0.02)
    folate = prepare(session, "Folsäure (Erythrozyten)", "7,0", "ng/ml", code="folate", code_source="user")
    assert folate.code == "folate"


def test_learned_alias_wins_unless_the_unit_contradicts(session: Session) -> None:
    add_user_alias(session, "glucose_fasting", "Glukose")
    assert_mapped(prepare(session, "Glukose", "92", "mg/dl"), "glucose_fasting", "mg/dL")
    add_user_alias(session, "neut_abs", "Neutrophile")
    assert resolve_codes(session, "Neutrophile", "laboratory")[0] == ("neut_abs", "user")
    assert_mapped(prepare(session, "Neutrophile", "3,9", "/nl"), "neut_abs", "10*3/uL")
    assert_mapped(prepare(session, "Neutrophile", "63", "%"), "neut_pct", "%")
    session.rollback()


# --- through the capture API ------------------------------------------------------------------------
def report_payload() -> dict:
    """A fictional report: electrophoresis twice per fraction, IFCC HbA1c, RBC folate, odd unit spellings."""
    rows = [
        ("Gesamteiweiß", "7,1", "g/dl", "6,6 - 8,3"),
        ("Albumin", "60,2", "%", "55,8 - 66,1"),
        ("Albumin", "4,27", "g/dl", "3,5 - 5,2"),
        ("Alpha-1-Globulin", "3,9", "%", "2,9 - 4,9"),
        ("Alpha-1-Globulin", "0,28", "g/dl", "0,2 - 0,4"),
        ("Alpha-2-Globulin", "9,8", "%", "7,1 - 11,8"),
        ("Alpha-2-Globulin", "0,70", "g/dl", "0,5 - 0,9"),
        ("Beta-Globulin", "11,6", "%", "8,4 - 13,1"),
        ("Beta-Globulin", "0,82", "g/dl", "0,6 - 1,0"),
        ("Gamma-Globulin", "14,5", "%", "11,1 - 18,8"),
        ("Gamma-Globulin", "1,03", "g/dl", "0,8 - 1,4"),
        ("HbA1c", "5,4", "%", "4,0 - 6,0"),
        ("HB-A1", "36", "mmol/mol", "bis 42"),
        ("Folsäure (Erythrozyten)", "512", "ng/ml Ery", "> 200 ng/ml Ery"),
        ("MCH", "29,5", "pg/Ery", "27 - 33"),
        ("Erythrozyten", "4,8", "Mill/µl", "4,2 - 5,4"),
        ("Thrombozyten", "245", "T/µl", "150 - 400"),
        ("Hämatokrit", "42", "Vol%", "37 - 47"),
        ("GFR", "95", "ml/min/1,73m2KOF", "> 60"),
    ]
    items = [
        {"raw_name": n, "raw_value": v, "raw_unit": u, "raw_reference": r, "raw_date": "12.03.26", "page_no": 1}
        for n, v, u, r in rows
    ]
    return {"lab_name": "Synthetisches Labor GmbH", "reported_on": "2026-03-13", "items": items}


EXPECTED = [
    ("total_protein", "g/dL"),
    ("albumin_pct", "%"),
    ("albumin", "g/dL"),
    ("alpha1_pct", "%"),
    ("alpha1_abs", "g/dL"),
    ("alpha2_pct", "%"),
    ("alpha2_abs", "g/dL"),
    ("beta_pct", "%"),
    ("beta_abs", "g/dL"),
    ("gamma_pct", "%"),
    ("gamma_abs", "g/dL"),
    ("hba1c", "%"),
    ("hba1c_ifcc", "mmol/mol"),
    ("folate_rbc", "ng/mL"),
    ("mch", "pg"),
    ("rbc", "10*6/uL"),
    ("plt", "10*3/uL"),
    ("hct", "%"),
    ("egfr", "mL/min/{1.73_m2}"),
]


def test_capture_maps_by_name_and_unit(labs_client: TestClient, labs_app: FastAPI, labs_person: dict) -> None:
    pid = labs_person["id"]
    response = labs_client.post("/api/v1/capture", json={"personId": pid, "kind": KIND, "payload": report_payload()})
    assert response.status_code == 201, response.text
    capture = response.json()
    items = capture["payload"]["items"]
    assert [(i["code"], i["unit"]) for i in items] == EXPECTED
    assert all(i["unit_ok"] is True and i["code_source"] == "catalog" for i in items)
    unit_checks = [c["status"] for c in capture["checks"] if c["rule"] == "unit_matches"]
    assert unit_checks == ["ok"] * len(EXPECTED)

    # a review correction survives normalisation (even against the unit) ...
    payload = capture["payload"]
    payload["items"][4].update({"code": "alpha1_pct", "code_source": "user"})
    updated = labs_client.put(f"/api/v1/capture/{capture['id']}/payload", json={"payload": payload}).json()
    assert updated["payload"]["items"][4]["code"] == "alpha1_pct"
    assert updated["payload"]["items"][4]["unit_ok"] is False
    # ... and a confirmed "correction" to what the mapping gives anyway is not learned as an alias
    payload = updated["payload"]
    payload["items"][4].update({"code": "alpha1_abs", "code_source": "user"})
    for item in payload["items"]:
        item["confirmed"] = True
    labs_client.put(f"/api/v1/capture/{capture['id']}/payload", json={"payload": payload})
    applied = labs_client.post(f"/api/v1/capture/{capture['id']}/apply")
    assert applied.status_code == 200, applied.text
    with labs_app.state.db.session() as session:
        assert session.scalars(select(CodeAlias).where(CodeAlias.source == "user")).all() == []

    values = labs_client.get("/api/v1/labs/values", params={"person_id": pid}).json()["items"]
    by_code = {v["code"]: v for v in values}
    assert sorted(by_code) == sorted(code for code, _ in EXPECTED)
    assert by_code["gamma_abs"]["rawUnit"] == "g/dl" and by_code["gamma_abs"]["valueNum"] == 1.03
    assert by_code["gamma_pct"]["rawName"] == by_code["gamma_abs"]["rawName"] == "Gamma-Globulin"
    assert by_code["hba1c_ifcc"]["rawName"] == "HB-A1" and by_code["hba1c_ifcc"]["refHigh"] == 42
    assert by_code["folate_rbc"]["rawUnit"] == "ng/ml Ery" and by_code["folate_rbc"]["unit"] == "ng/mL"

    matrix = labs_client.get("/api/v1/labs/matrix", params={"person_id": pid}).json()
    panels = {row["code"]: row["panel"] for row in matrix["rows"]}
    assert {panels[f"{slug}_{kind}"] for _, slug in FRACTIONS for kind in ("pct", "abs")} == {"elektrophorese"}
    assert (panels["hba1c_ifcc"], panels["folate_rbc"]) == ("glukose", "vitamine")
