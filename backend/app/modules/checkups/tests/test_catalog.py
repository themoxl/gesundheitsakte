"""Catalog schema ``checkups/v1``: the repo catalog validates, broken files are rejected, cache reloads."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.catalog import CatalogError
from app.config import REPO_ROOT
from app.modules.checkups.catalog import (
    CalendarYearGapInterval,
    ChildWindowInterval,
    EveryNYearsInterval,
    get_catalog,
    validate_catalog,
)

HEADER = 'schema: checkups/v1\nsource: "synthetic test catalog"\nvalid_from: 2026-01-01\n'
RULE = """
  - id: {id}
    names: {{de: Test, en: Test}}
    age: {{min: 18}}
    interval: {{type: once}}
    source_url: "https://example.org/rule"
"""


def write(directory: Path, name: str, text: str) -> None:
    (directory / "checkups").mkdir(parents=True, exist_ok=True)
    (directory / "checkups" / name).write_text(text, encoding="utf-8")


def test_repo_catalog_is_valid() -> None:
    catalog = validate_catalog(REPO_ROOT / "catalog")
    expected = {
        "checkup_18_34",
        "checkup_35",
        "skin_cancer_35",
        "colorectal_ifobt_50",
        "colorectal_colonoscopy_50",
        "mammography_50_75",
        "mammography_45_49",
        "dental_adult",
        "dental_child",
        *(f"u{n}" for n in range(1, 10)),
        "u7a",
        "j1",
    }
    assert expected <= set(catalog.rules)
    assert isinstance(catalog.rules["skin_cancer_35"].rule.interval, CalendarYearGapInterval)
    colonoscopy = catalog.rules["colorectal_colonoscopy_50"].rule
    assert isinstance(colonoscopy.interval, EveryNYearsInterval) and colonoscopy.interval.max_count == 2
    assert colonoscopy.needs_review is True
    assert catalog.rules["mammography_45_49"].rule.start_unknown is True
    assert isinstance(catalog.rules["u9"].rule.interval, ChildWindowInterval)
    for item in catalog.rules.values():
        assert item.rule.source_url.startswith("https://")
        assert item.valid_from is not None
        if item.rule.needs_review:
            assert item.rule.notes is not None, item.id
    # check-up and skin cancer screening: review hint, rule stays valid
    for rule_id in ("checkup_18_34", "checkup_35", "skin_cancer_35"):
        assert catalog.rules[rule_id].valid_until is None
        assert str(catalog.rules[rule_id].rule.review_by) == "2027-12-31"
    bonus = catalog.bonus
    assert bonus is not None
    assert [(level.years, level.percent) for level in bonus.levels] == [(0, 60), (5, 70), (10, 75)]
    assert bonus.exempt_years == [2020] and bonus.tolerated_gaps == 1
    assert any("[ungeprüft]" in note.de for note in bonus.unverified_notes)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (
            HEADER + "rules:\n  - id: Bad-Id\n    names: {de: x, en: x}\n    interval: {type: once}\n"
            '    source_url: "https://example.org"\n',
            "id",
        ),
        (
            HEADER + "rules:\n  - id: u1\n    names: {de: x, en: x}\n    interval: {type: child_window}\n"
            '    source_url: "https://example.org"\n',
            "window",
        ),
        (
            HEADER + "rules:\n  - id: x\n    names: {de: x, en: x}\n    interval: {type: weekly}\n"
            '    source_url: "https://example.org"\n',
            "interval",
        ),
        (
            HEADER + "rules:\n  - id: x\n    names: {de: x, en: x}\n    interval: {type: once}\n"
            '    source_url: "http://insecure.example.org"\n',
            "source_url",
        ),
        (
            HEADER + "rules:\n  - id: x\n    names: {de: x, en: x}\n    interval: {type: once}\n"
            '    source_url: "https://example.org"\n    unknown_key: 1\n',
            "unknown_key",
        ),
        (
            HEADER + "rules: []\nbonus:\n  rules: [missing]\n  levels: [{years: 0, percent: 60}]\n"
            '  sources: [{label: x, url: "https://example.org"}]\n',
            "unknown rules",
        ),
    ],
)
def test_invalid_files_are_rejected(tmp_path: Path, text: str, message: str) -> None:
    write(tmp_path, "broken.yaml", text)
    with pytest.raises(CatalogError, match=message):
        validate_catalog(tmp_path)


def test_duplicate_ids_across_files(tmp_path: Path) -> None:
    write(tmp_path, "a.yaml", HEADER + "rules:" + RULE.format(id="same"))
    write(tmp_path, "b.yaml", HEADER + "rules:" + RULE.format(id="same"))
    with pytest.raises(CatalogError, match="duplicate"):
        validate_catalog(tmp_path)


def test_drafts_are_ignored_and_cache_reloads(tmp_path: Path) -> None:
    write(tmp_path, "_draft.yaml", "this: [is not valid")
    write(tmp_path, "one.yaml", HEADER + "rules:" + RULE.format(id="first"))
    assert list(get_catalog(tmp_path).rules) == ["first"]
    path = tmp_path / "checkups" / "one.yaml"
    path.write_text(HEADER + "rules:" + RULE.format(id="first") + RULE.format(id="second"), encoding="utf-8")
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    assert list(get_catalog(tmp_path).rules) == ["first", "second"]


def test_empty_catalog_dir(tmp_path: Path) -> None:
    catalog = get_catalog(tmp_path)
    assert catalog.rules == {} and catalog.bonus is None
