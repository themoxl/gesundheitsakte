from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.catalog import CatalogError
from app.config import REPO_ROOT, Settings
from app.core.observations.catalog import validate_catalog
from app.core.observations.service import (
    AliasMatch,
    add_user_alias,
    normalize_unit,
    resolve_code,
    resolve_codes,
    upsert_observation,
)
from app.core.observations.units import convert
from tests.helpers import ORIGIN, PASSWORD, create_person

LABS = """
schema: observations/v1
category: laboratory
panel: stoffwechsel
source: "synthetic test catalog"
codes:
  - id: glucose
    loinc: "2345-7"
    names: {de: Glukose, en: Glucose}
    canonical_unit: mg/dL
    molar_mass: 180.16
    plausible: {min: 10, max: 1000}
    aliases: {de: ["Glucose nüchtern", "Blutzucker"], en: [Glucose fasting]}
  - id: hba1c
    loinc: "4548-4"
    names: {de: HbA1c, en: HbA1c}
    canonical_unit: "%"
units:
  - {raw: "mg/dl", ucum: mg/dL}
  - {raw: "g/l", ucum: g/L}
  - {raw: "G/l", ucum: "10*9/L", exact: true}
"""


@pytest.fixture
def lab_app(make_app, settings: Settings) -> FastAPI:
    (Path(settings.catalog_dir) / "observations" / "labs-test.yaml").write_text(LABS, encoding="utf-8")
    return make_app()


@pytest.fixture
def lab_client(lab_app: FastAPI) -> Iterator[TestClient]:
    with TestClient(lab_app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        client.post("/api/v1/auth/setup", json={"username": "admin", "password": PASSWORD})
        yield client


def test_catalog_loaded_at_startup(lab_client: TestClient, lab_app: FastAPI) -> None:
    codes = lab_client.get("/api/v1/observations/codes", params={"category": "laboratory"}).json()
    assert [c["id"] for c in codes["items"]] == ["glucose", "hba1c"]
    glucose = lab_client.get("/api/v1/observations/codes/glucose").json()
    assert glucose["names"] == {"de": "Glukose", "en": "Glucose"} and glucose["molarMass"] == 180.16
    with lab_app.state.db.session() as session:
        assert resolve_code(session, "  BLUTZUCKER ") == "glucose"
        assert resolve_code(session, "Glucose nüchtern:") == "glucose"
        assert resolve_code(session, "HbA1c", category="vital-signs") is None


SHARED = """
schema: observations/v1
category: laboratory
source: "synthetic test catalog"
codes:
  - id: fraction_abs
    names: {de: Fraktion absolut, en: Fraction absolute}
    canonical_unit: g/dL
    sort_order: 20
    aliases: {de: [Fraktion]}
  - id: fraction_pct
    names: {de: Fraktion relativ, en: Fraction relative}
    canonical_unit: "%"
    sort_order: 10
    aliases: {de: [Fraktion]}
  - id: other
    names: {de: Anderer Wert, en: Other value}
    canonical_unit: mg/dL
    sort_order: 5
"""


def test_resolve_codes_returns_every_match(make_app, settings: Settings) -> None:
    """One printed name may belong to several codes: learned (user) aliases first, then catalog sort order."""
    (Path(settings.catalog_dir) / "observations" / "shared.yaml").write_text(SHARED, encoding="utf-8")
    app = make_app()
    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}), app.state.db.session() as session:
        assert resolve_codes(session, " fraktion ") == [
            AliasMatch("fraction_pct", "catalog"),
            AliasMatch("fraction_abs", "catalog"),
        ]
        assert resolve_code(session, "Fraktion") == "fraction_pct"
        assert resolve_codes(session, "Fraktion", category="vital-signs") == []
        assert resolve_codes(session, "  ") == []
        add_user_alias(session, "other", "Fraktion")
        assert [m.code_id for m in resolve_codes(session, "Fraktion")] == ["other", "fraction_pct", "fraction_abs"]
        assert resolve_codes(session, "Fraktion")[0].source == "user"
        assert resolve_code(session, "Fraktion") == "other"


def test_manual_observation_and_series(lab_client: TestClient) -> None:
    person = create_person(lab_client, "Anna")
    body = {
        "personId": person["id"],
        "category": "laboratory",
        "code": "glucose",
        "valueNum": 5.5,
        "unit": "mmol/L",
        "effectiveAt": "2026-03-12T08:00:00Z",
        "effectivePrecision": "date",
    }
    created = lab_client.post("/api/v1/observations", json=body)
    assert created.status_code == 201, created.text
    data = created.json()
    assert data["source"] == "manual" and data["verifiedAt"] is not None
    assert data["unitCanonical"] == "mg/dL" and abs(data["valueCanonical"] - 99.09) < 0.1
    series = lab_client.get("/api/v1/observations/series", params={"person_id": person["id"], "code": "glucose"})
    assert series.json()["code"]["id"] == "glucose" and len(series.json()["points"]) == 1
    filtered = lab_client.get(
        "/api/v1/observations", params={"person_id": person["id"], "date_from": "2026-03-13"}
    ).json()
    assert filtered["total"] == 0
    bad = lab_client.post("/api/v1/observations", json={**body, "code": "nope"})
    assert bad.status_code == 400 and bad.json()["detail"]["code"] == "unknown_code"


def test_unmapped_values_with_equal_results_are_not_merged(lab_client: TestClient, lab_app: FastAPI) -> None:
    """Allergy panels: several unmapped specific-IgE lines often share the same result on one day."""
    person = create_person(lab_client, "Anna")
    when = datetime(2026, 3, 12, tzinfo=UTC)

    def add(raw_name: str | None, code: str | None = None) -> tuple[str, bool]:
        data = {
            "person_id": person["id"],
            "category": "laboratory",
            "effective_at": when,
            "source": "document",
            "code": code,
            "raw_name": raw_name,
            "value_num": 0.01,
            "unit": "[IU]/mL",
        }
        with lab_app.state.db.session() as session:
            obs, created = upsert_observation(session, data)
            session.commit()
            return obs.id, created

    alder, created = add("Spez. IgE T2 Erlenpollen")
    assert created
    birch, created = add("Spez. IgE T3 Birkenpollen")
    assert created and birch != alder
    assert add("Spez. IgE T2 Erlenpollen") == (alder, False)  # same printed name = same value
    assert add(None)[1] is True  # nothing to compare an unnamed, uncoded value with
    first, _ = add("x", code="glucose")
    assert add("y", code="glucose") == (first, False)  # coded values still merge across names


def test_invalid_catalog_is_reported(tmp_path: Path) -> None:
    (tmp_path / "observations").mkdir()
    (tmp_path / "observations" / "a.yaml").write_text(LABS, encoding="utf-8")
    (tmp_path / "observations" / "b.yaml").write_text(LABS, encoding="utf-8")
    with pytest.raises(CatalogError, match="already defined"):
        validate_catalog(tmp_path)
    (tmp_path / "observations" / "b.yaml").write_text("schema: observations/v1\ncodes: [{id: X}]", encoding="utf-8")
    with pytest.raises(CatalogError):
        validate_catalog(tmp_path)


def test_repo_catalog_is_valid() -> None:
    validate_catalog(REPO_ROOT / "catalog")


def test_unit_conversion() -> None:
    assert convert(5.5, "mmol/L", "mg/dL", molar_mass=180.16) == pytest.approx(99.088, rel=1e-3)
    assert convert(14.2, "g/dL", "g/L") == pytest.approx(142)
    assert convert(6.1, "10*3/uL", "10*9/L") == pytest.approx(6.1)
    assert convert(38.5, "Cel", "[degF]") == pytest.approx(101.3)
    assert convert(180, "[lb_av]", "kg") == pytest.approx(81.65, rel=1e-3)
    assert convert(1, "mg/dL", "mmol/L") is None  # needs molar mass
    assert convert(1, "furlong", "kg") is None


def test_unit_conversion_handles_ucum_annotations_and_garbage() -> None:
    # eGFR: labs print "ml/min", the catalog uses the UCUM annotation {1.73_m2} (dimensionless)
    assert convert(82, "mL/min", "mL/min/{1.73_m2}") == pytest.approx(82)
    assert convert(5, "{cells}/uL", "/uL") == pytest.approx(5)
    # unparsable unit text means "not convertible", never an exception
    for broken in ("1.73_m2", "3x/min", "((", "mL/min/{"):
        assert convert(1, broken, "g/L") is None
        assert convert(1, "g/L", broken) is None


def test_unit_alias_exact_spelling_first(lab_client: TestClient, lab_app: FastAPI) -> None:
    with lab_app.state.db.session() as session:
        assert normalize_unit(session, "G/l") == "10*9/L"  # giga per litre (cell counts), case-sensitive
        assert normalize_unit(session, "g/l") == "g/L"
        assert normalize_unit(session, "G/L") == "g/L"  # no exact entry -> case-insensitive alias
        assert normalize_unit(session, " MG/DL ") == "mg/dL"
        assert normalize_unit(session, "mmol/l") == "mmol/l"  # unknown spellings stay as printed
