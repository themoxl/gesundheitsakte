"""Validity of the repo lab catalog (catalog/observations/labs*.yaml, catalog/derived) and unit handling."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest

from app.config import REPO_ROOT
from app.core.observations.catalog import validate_catalog
from app.core.observations.units import convert
from app.modules.labs.derived import DerivedMarker, FormulaError, compile_formula, load_markers
from app.modules.labs.service import DERIVED_PANEL, PANELS, UNMAPPED_PANEL
from app.modules.labs.units import (
    UNIT_SIBLINGS,
    UNIT_SYSTEMS,
    CodeCandidate,
    CodeInfo,
    convert_for,
    convertible,
    pick_by_unit,
    unit_decimals,
)
from app.text import normalize_key

CATALOG = REPO_ROOT / "catalog"
LABS_I18N = REPO_ROOT / "frontend" / "src" / "modules" / "labs" / "i18n"
# UCUM units pint cannot parse; values are only compared when the unit is identical
UNPARSEABLE = {"mL/min/{1.73_m2}", "[pH]"}
# names printed for several codes on purpose; the printed unit tells them apart (labs service resolve_lab_value)
SHARED_NAME_FAMILIES = {
    frozenset({"alpha1_pct", "alpha1_abs"}),
    frozenset({"alpha2_pct", "alpha2_abs"}),
    frozenset({"beta_pct", "beta_abs"}),
    frozenset({"gamma_pct", "gamma_abs"}),
    frozenset({"hba1c", "hba1c_ifcc"}),
}


def lab_files():
    return [(p, d) for p, d in validate_catalog(CATALOG) if p.name.startswith("labs")]


def lab_codes():
    return [code for _, data in lab_files() for code in data.codes]


def code_info(item) -> CodeInfo:
    return CodeInfo(
        id=item.id,
        names=dict(item.names),
        panel=item.panel,
        canonical_unit=item.canonical_unit,
        molar_mass=item.molar_mass,
        plausible_min=item.plausible.min if item.plausible else None,
        plausible_max=item.plausible.max if item.plausible else None,
        decimals=item.decimals,
        value_type=item.value_type,
        sort_order=item.sort_order or 0,
        loinc=item.loinc,
    )


def alias_owners() -> dict[str, set[str]]:
    owners: dict[str, set[str]] = {}
    for code in lab_codes():
        keys = {normalize_key(code.id)} | {normalize_key(n) for n in code.names.values()}
        keys |= {normalize_key(a) for aliases in code.aliases.values() for a in aliases}
        for key in keys:
            owners.setdefault(key, set()).add(code.id)
    return owners


def test_catalog_validates_and_has_enough_codes() -> None:
    codes = lab_codes()
    assert len(codes) >= 120
    assert all(code.category in (None, "laboratory") for code in codes)
    assert all(data.category == "laboratory" for _, data in lab_files())


def test_names_and_aliases_unique_after_normalisation() -> None:
    """A name belongs to one code, except in the declared families that the printed unit tells apart."""
    clashes = {k: v for k, v in alias_owners().items() if len(v) > 1}
    assert {frozenset(v) for v in clashes.values()} == SHARED_NAME_FAMILIES
    assert not [k for k, v in clashes.items() if v & {"folate", "folate_rbc", "albumin", "albumin_pct"}]


def test_shared_names_are_told_apart_by_unit() -> None:
    codes = {c.id: c for c in lab_codes()}
    for family in SHARED_NAME_FAMILIES:
        infos = [code_info(codes[i]) for i in sorted(family, key=lambda i: codes[i].sort_order or 0)]
        units = [info.canonical_unit for info in infos]
        assert all(units) and len(set(units)) == len(units), family  # distinct canonical units
        for info in infos:
            assert info.canonical_unit is not None
            picked = pick_by_unit([CodeCandidate(other, info.canonical_unit) for other in infos])
            assert picked is not None and picked.info.id == info.id, (family, info.id)
        others = [(a, b) for a in infos for b in infos if a.id != b.id and not {a.id, b.id} <= {"hba1c", "hba1c_ifcc"}]
        assert not [(a.id, b.id) for a, b in others if convertible(a, b.canonical_unit)]  # one unit, one code
    assert pick_by_unit([CodeCandidate(code_info(codes[i]), "g/L") for i in ("gamma_pct", "gamma_abs")]) is not None
    assert pick_by_unit([CodeCandidate(code_info(codes[i]), "mmol/L") for i in ("gamma_pct", "gamma_abs")]) is None


def test_unit_aliases_unique_and_convertible() -> None:
    # exact spellings ("G/l") are compared as printed, normalised aliases ("g/l") case-insensitively
    raws = [
        (u.raw.strip() if u.exact else normalize_key(u.raw), u.exact) for _, data in lab_files() for u in data.units
    ]
    assert [k for k, n in Counter(raws).items() if n > 1] == []
    for _, data in lab_files():
        for unit in data.units:
            if unit.ucum in UNPARSEABLE:
                continue
            assert convert(1.0, unit.ucum, unit.ucum) == 1.0


def test_code_fields_are_sane() -> None:
    for code in lab_codes():
        assert code.panel in PANELS, code.id
        assert code.sort_order is not None
        if code.value_type == "quantity":
            assert code.canonical_unit, code.id
        if code.plausible:
            assert code.plausible.min is None or code.plausible.max is None or code.plausible.min < code.plausible.max
        if code.molar_mass is not None:
            assert code.molar_mass > 0
        if code.canonical_unit and code.canonical_unit not in UNPARSEABLE and code.canonical_unit != "1":
            # every canonical unit must be understood by the converter
            assert convert(1.0, code.canonical_unit, code.canonical_unit) == 1.0


def test_every_code_has_a_specific_panel() -> None:
    codes = lab_codes()
    # "sonstige" only catches codes without a panel; the repo catalog assigns every code to a real group
    assert [code.id for code in codes if code.panel == "sonstige"] == []
    assert {code.panel for code in codes} == set(PANELS) - {"sonstige"}
    orders = [code.sort_order for code in codes]
    assert [o for o, n in Counter(orders).items() if n > 1] == []


def test_panel_assignments() -> None:
    panel = {code.id: code.panel for code in lab_codes()}
    assert {panel[c] for c in ("ck", "ldh", "nt_probnp")} == {"herz"}
    assert {panel[c] for c in ("psa", "psa_free")} == {"tumormarker"}
    assert panel["ige_total"] == "immunologie"
    assert {panel[c] for c in ("total_protein", "albumin", "albumin_pct", "gamma_pct")} == {"elektrophorese"}
    assert {panel[f"{f}_{k}"] for f in ("alpha1", "alpha2", "beta", "gamma") for k in ("pct", "abs")} == {
        "elektrophorese"
    }
    assert (panel["hba1c"], panel["hba1c_ifcc"], panel["folate"], panel["folate_rbc"]) == (
        "glukose",
        "glukose",
        "vitamine",
        "vitamine",
    )
    assert {panel[c] for c in ("ast", "alt", "ggt", "alp", "bilirubin_total", "che")} == {"leber"}
    assert {panel[c] for c in ("tpo_ab", "tg_ab", "trak")} == {"schilddruese"}


def test_every_panel_has_a_label() -> None:
    if not LABS_I18N.is_dir():
        pytest.skip("frontend sources not available")
    for lang in ("de", "en"):
        labels = json.loads((LABS_I18N / f"{lang}.json").read_text(encoding="utf-8"))["panels"]
        assert [p for p in (*PANELS, DERIVED_PANEL, UNMAPPED_PANEL) if not labels.get(p)] == [], lang


def test_unit_systems_convert_both_ways() -> None:
    codes = {c.id: c for c in lab_codes()}
    for code_id, (conventional, si) in UNIT_SYSTEMS.items():
        assert code_id in codes, code_id
        item = codes[code_id]
        info = code_info(item)
        there = convert_for(info, 10.0, conventional, si)
        assert there is not None, code_id
        back = convert_for(info, there, si, conventional)
        assert back == pytest.approx(10.0, rel=1e-6), code_id
        assert convert_for(info, 10.0, item.canonical_unit, conventional) is not None, code_id


def test_known_conversions() -> None:
    codes = {c.id: c for c in lab_codes()}
    glucose = codes["glucose"]
    assert convert(100, "mg/dL", "mmol/L", glucose.molar_mass) == pytest.approx(5.55, abs=0.01)
    creatinine = codes["creatinine"]
    assert convert(1.0, "mg/dL", "umol/L", creatinine.molar_mass) == pytest.approx(88.4, abs=0.1)
    chol = codes["cholesterol_total"]
    assert convert(200, "mg/dL", "mmol/L", chol.molar_mass) == pytest.approx(5.17, abs=0.01)
    tg = codes["triglycerides"]
    assert convert(150, "mg/dL", "mmol/L", tg.molar_mass) == pytest.approx(1.69, abs=0.01)
    vit_d = codes["vitamin_d25"]
    assert convert(30, "ng/mL", "nmol/L", vit_d.molar_mass) == pytest.approx(74.9, abs=0.2)
    hb = codes["hb"]
    assert convert(14, "g/dL", "mmol/L", hb.molar_mass) == pytest.approx(8.69, abs=0.01)
    assert convert(7.5, "10*9/L", "10*3/uL") == pytest.approx(7.5)


def test_hba1c_codes_convert_with_the_master_equation() -> None:
    codes = {c.id: code_info(c) for c in lab_codes()}
    ngsp, ifcc = codes["hba1c"], codes["hba1c_ifcc"]
    assert (ngsp.canonical_unit, ifcc.canonical_unit) == ("%", "mmol/mol")
    assert convert_for(ifcc, 5.9, "%", "mmol/mol") == pytest.approx(41.0, abs=0.1)
    assert convert_for(ngsp, 41.0, "mmol/mol", "%") == pytest.approx(5.9, abs=0.01)
    assert (unit_decimals(ngsp, "mmol/mol"), unit_decimals(ifcc, "mmol/mol"), unit_decimals(ifcc, "%")) == (0, 0, 1)


def test_unit_siblings_exist() -> None:
    codes = {c.id for c in lab_codes()}
    assert set(UNIT_SIBLINGS) <= codes


def test_derived_markers_reference_known_codes() -> None:
    codes = {c.id for c in lab_codes()}
    markers = load_markers(CATALOG)
    assert {m.id for m in markers} >= {"tg_hdl_ratio", "tyg_index", "ldl_hdl_ratio", "nlr", "de_ritis", "non_hdl_calc"}
    for marker in markers:
        assert marker.all_codes() <= codes, marker.id
        assert marker.reference


def test_derived_marker_evaluation() -> None:
    markers = {m.id: m for m in load_markers(CATALOG)}
    assert markers["tg_hdl_ratio"].evaluate({"triglycerides": 150, "hdl": 50}) == 3.0
    tyg = markers["tyg_index"].evaluate({"triglycerides": 150, "glucose_fasting": 90})
    assert tyg == pytest.approx(8.82, abs=0.01)
    assert markers["non_hdl_calc"].evaluate({"cholesterol_total": 210, "hdl": 55}) == 155
    assert markers["de_ritis"].evaluate({"ast": 20, "alt": 0}) is None  # division by zero -> undefined
    assert markers["tg_hdl_ratio"].evaluate({"triglycerides": 150}) is None  # missing input


def test_formula_whitelist() -> None:
    compile_formula("ln(a * b / 2) + sqrt(a) - log10(b)", {"a", "b"})
    for bad in ("__import__('os')", "a ** 2", "open('x')", "a.b", "c + 1", "[a]", "a if b else 1"):
        with pytest.raises(FormulaError):
            compile_formula(bad, {"a", "b"})
    with pytest.raises(ValueError):
        DerivedMarker(id="x", names={"de": "x", "en": "x"}, inputs=["a"], formula="a + q", reference="ref")


def test_derived_loader_rejects_duplicates(tmp_path: Path) -> None:
    folder = tmp_path / "derived"
    folder.mkdir()
    marker = """
  - id: same
    names: {de: X, en: X}
    inputs: [a]
    formula: "a"
    reference: "Testquelle"
"""
    for name in ("a.yaml", "b.yaml"):
        (folder / name).write_text(f"schema: derived/v1\nsource: test\nmarkers:{marker}", encoding="utf-8")
    from app.catalog import CatalogError

    with pytest.raises(CatalogError):
        load_markers(tmp_path)
