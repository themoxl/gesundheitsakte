"""Rule engine and catalog loader (pure, no database). Synthetic catalog and dates."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
import yaml

from app.catalog import CatalogError
from app.config import REPO_ROOT
from app.modules.immunizations.catalog import ImmunizationCatalogFile, build_catalog, get_catalog, load
from app.modules.immunizations.rules import UNASSIGNED, Dose, add_interval, age_on, evaluate, summarize_rules

TODAY = date(2026, 12, 3)

CATALOG = {
    "schema": "immunizations/v1",
    "source": "Synthetische Testquelle",
    "source_url": "https://example.org/quelle",
    "valid_from": "2026-01-01",
    "due_soon_days": 60,
    "targets": [
        {"id": "tetanus", "names": {"de": "Tetanus", "en": "Tetanus"}},
        {"id": "diphtheria", "names": {"de": "Diphtherie", "en": "Diphtheria"}},
        {"id": "hpv", "names": {"de": "HPV", "en": "HPV"}, "aliases": ["Papillom"]},
        {"id": "influenza", "names": {"de": "Influenza", "en": "Influenza"}},
    ],
    "products": [
        {"id": "td", "names": {"de": "Td", "en": "Td"}, "aliases": ["Td-pur"], "targets": ["tetanus", "diphtheria"]},
        {"id": "tet", "names": {"de": "Tetanus mono", "en": "Tetanus mono"}, "targets": ["tetanus"]},
    ],
    "rules": [
        {
            "id": "td_booster",
            "names": {"de": "Td-Auffrischung", "en": "Td booster"},
            "targets": ["tetanus", "diphtheria"],
            "age": {"min": 18},
            "interval": {"years": 10},
            "needs_review": False,
        },
        {
            "id": "hpv_window",
            "names": {"de": "HPV", "en": "HPV"},
            "targets": ["hpv"],
            "age": {"min": 9, "max": 14},
            "doses": 2,
            "needs_review": True,
        },
        {
            "id": "future_rule",
            "names": {"de": "Zukunft", "en": "Future"},
            "targets": ["influenza"],
            "interval": {"years": 1},
            "valid_from": "2030-01-01",
        },
    ],
}


def _catalog(data: dict | None = None):
    model = ImmunizationCatalogFile.model_validate(data or CATALOG)
    return build_catalog([(Path("test.yaml"), model)])


def _dose(day: date, targets: tuple[str, ...] = ("tetanus", "diphtheria"), id_: str = "d") -> Dose:
    return Dose(id=f"{id_}-{day.isoformat()}", administered_on=day, vaccine_name="Td-pur", targets=targets)


def _rule(statuses, target: str, rule_id: str):
    status = next(s for s in statuses if s.target_id == target)
    return next(e for e in status.evaluations if e.rule.id == rule_id)


def test_age_and_interval() -> None:
    assert age_on(date(2000, 12, 4), TODAY) == 25
    assert age_on(date(2000, 12, 3), TODAY) == 26
    assert add_interval(date(2016, 2, 29), years=10) == date(2026, 2, 28)


@pytest.mark.parametrize(
    ("last", "expected"),
    [
        (date(2015, 3, 1), "due"),
        (date(2017, 1, 15), "due_soon"),
        (date(2020, 6, 1), "current"),
    ],
)
def test_booster_status(last: date, expected: str) -> None:
    statuses = evaluate(_catalog(), date(1980, 1, 1), [_dose(last)], TODAY)
    evaluation = _rule(statuses, "tetanus", "td_booster")
    assert evaluation.status == expected
    assert evaluation.due_on == add_interval(last, years=10)
    assert evaluation.last_dose is not None and evaluation.last_dose.administered_on == last


def test_booster_without_dose_and_age_window() -> None:
    adult = evaluate(_catalog(), date(1980, 1, 1), [], TODAY)
    assert _rule(adult, "tetanus", "td_booster").status == "no_entry"
    # a 10-year-old without doses: the adult booster does not apply yet
    child = evaluate(_catalog(), date(2016, 3, 21), [], TODAY)
    assert all(e.rule.id != "td_booster" for s in child for e in s.evaluations)
    # dose at 9 -> due at 19 (adult age) -> rule applies and is current
    teen = evaluate(_catalog(), date(2016, 3, 21), [_dose(date(2025, 6, 1))], TODAY)
    assert _rule(teen, "tetanus", "td_booster").status == "current"


def test_window_rules() -> None:
    catalog = _catalog()
    birth = date(2016, 3, 21)  # 10 years old
    open_ = evaluate(catalog, birth, [], TODAY)
    hpv = _rule(open_, "hpv", "hpv_window")
    assert hpv.status == "open" and hpv.due_on == date(2025, 3, 21) and hpv.window_end == date(2031, 3, 20)
    doses = [_dose(date(2025, 9, 1), ("hpv",), "a"), _dose(date(2026, 3, 1), ("hpv",), "b")]
    assert _rule(evaluate(catalog, birth, doses, TODAY), "hpv", "hpv_window").status == "complete"
    # a dose before the window does not count
    early = [_dose(date(2024, 1, 1), ("hpv",), "a"), _dose(date(2026, 3, 1), ("hpv",), "b")]
    counted = _rule(evaluate(catalog, birth, early, TODAY), "hpv", "hpv_window")
    assert counted.status == "open" and counted.doses_counted == 1
    # window over: not recorded (neutral), window not begun: not shown
    assert _rule(evaluate(catalog, date(2008, 1, 1), [], TODAY), "hpv", "hpv_window").status == "not_recorded"
    assert not [s for s in evaluate(catalog, date(2019, 1, 1), [], TODAY) if s.target_id == "hpv"]


def test_inactive_rule_unassigned_and_no_birth_date() -> None:
    catalog = _catalog()
    flu = Dose("f", date(2026, 10, 1), "Grippe", ("influenza",))
    loose = Dose("x", date(2026, 1, 1), "Unbekannt", ())
    statuses = evaluate(catalog, date(1950, 1, 1), [flu, loose], TODAY)
    influenza = next(s for s in statuses if s.target_id == "influenza")
    assert influenza.evaluations == []  # rule only valid from 2030
    assert statuses[-1].target_id == UNASSIGNED and statuses[-1].doses == [loose]
    without_birth = evaluate(catalog, None, [_dose(date(2010, 1, 1))], TODAY)
    assert [s.target_id for s in without_birth] == ["tetanus", "diphtheria"]
    assert all(not s.evaluations for s in without_birth)


def test_summary_picks_earliest_due_and_ranks() -> None:
    catalog = _catalog()
    doses = [
        Dose("t", date(2014, 5, 1), "Tetanus mono", ("tetanus",)),
        Dose("d", date(2020, 5, 1), "Td-pur", ("tetanus", "diphtheria")),
        Dose("o", date(2013, 5, 1), "Td-pur", ("diphtheria",)),
    ]
    statuses = evaluate(catalog, date(1980, 1, 1), doses, TODAY)
    # tetanus last 2020 (current), diphtheria last 2020 too -> current; summary uses earliest due
    summaries = summarize_rules(statuses)
    td = next(s for s in summaries if s.rule.id == "td_booster")
    assert td.status == "current" and td.due_on == date(2030, 5, 1)
    only_old = evaluate(catalog, date(1980, 1, 1), [doses[0]], TODAY)
    td_old = next(s for s in summarize_rules(only_old) if s.rule.id == "td_booster")
    assert td_old.status == "due" and td_old.last_dose is not None and td_old.last_dose.id == "t"


def test_catalog_matching_and_errors(tmp_path: Path) -> None:
    catalog = _catalog()
    assert catalog.match_product("td-PUR").id == "td"  # type: ignore[union-attr]
    assert catalog.match_product("Td-pur 0,5 ml").id == "td"  # type: ignore[union-attr]
    assert catalog.match_product("Unbekannt") is None
    assert catalog.match_target("papillom").id == "hpv"  # type: ignore[union-attr]
    rule = catalog.rules["td_booster"]
    assert rule.source == "Synthetische Testquelle" and rule.source_url == "https://example.org/quelle"
    assert catalog.rules["hpv_window"].kind == "window" and catalog.rules["hpv_window"].needs_review

    bad = {**CATALOG, "products": [{"id": "x", "names": {"de": "X", "en": "X"}, "targets": ["nope"]}]}
    with pytest.raises(CatalogError):
        _catalog(bad)
    dup = {
        **CATALOG,
        "products": [
            {"id": "a", "names": {"de": "A", "en": "A"}, "aliases": ["Gleich"], "targets": ["tetanus"]},
            {"id": "b", "names": {"de": "B", "en": "B"}, "aliases": ["gleich"], "targets": ["tetanus"]},
        ],
    }
    with pytest.raises(CatalogError):
        _catalog(dup)
    with pytest.raises(ValueError):
        ImmunizationCatalogFile.model_validate(
            {**CATALOG, "rules": [{"id": "w", "names": {"de": "W", "en": "W"}, "targets": ["hpv"], "kind": "window"}]}
        )

    folder = tmp_path / "immunizations"
    folder.mkdir()
    (folder / "ok.yaml").write_text(yaml.safe_dump(CATALOG, allow_unicode=True), encoding="utf-8")
    assert get_catalog(tmp_path).loaded
    (folder / "broken.yaml").write_text("schema: immunizations/v1\nsource: x\n", encoding="utf-8")
    assert not get_catalog(tmp_path).loaded  # invalid file -> empty catalog, app keeps running


def test_repo_catalog_is_valid() -> None:
    catalog = load(REPO_ROOT / "catalog")
    assert catalog.loaded and "td_booster" in catalog.rules
    td = catalog.rules["td_booster"]
    assert not td.needs_review and td.interval_years == 10 and td.age_min == 18
    assert "rki.de" in (td.source_url or "")
    for rule in catalog.rules.values():
        assert rule.source_url and rule.valid_from <= TODAY
    assert catalog.match_product("Boostrix").targets == ("tetanus", "diphtheria", "pertussis")  # type: ignore[union-attr]
    assert catalog.match_product("Infanrix hexa").id == "hexavalent"  # type: ignore[union-attr]
    assert catalog.match_product("Stamaril").targets == ("yellow_fever",)  # type: ignore[union-attr]
    assert catalog.match_product("Imvanex").targets == ("mpox", "smallpox")  # type: ignore[union-attr]
    assert catalog.match_target("Tollwut").id == "rabies"  # type: ignore[union-attr]
    assert not catalog.rules["covid19_60"].active_on(date(2026, 7, 9))
