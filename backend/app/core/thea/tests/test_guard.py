"""Answer checker: boundary catalog (every example in grenzen.yaml is a test case), numbers, references."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.config import REPO_ROOT
from app.core.thea.contract import TheaEntityRef, TheaFact, TheaSource
from app.core.thea.guard import (
    GrenzenFile,
    get_guard,
    number_candidates,
    number_issues,
    ref_issues,
    referenced_ids,
)

GUARD = get_guard(REPO_ROOT / "catalog")
CASES = [
    (rule.id, lang, text, expect)
    for rule in GUARD.grenzen.rules
    for expect, group in (("block", rule.examples.block), ("allow", rule.examples.allow))
    for lang, texts in group.items()
    for text in texts
]


def fact(fid: str, value: str, unit: str | None = None, label: str = "Messwert") -> TheaFact:
    return TheaFact(
        id=fid,
        label=label,
        value=value,
        unit=unit,
        at=datetime(2026, 3, 12, tzinfo=UTC),
        source=TheaSource(id=fid, kind="observation", ref=TheaEntityRef(type="observation", id="o1", label="Labor")),
    )


def test_catalog_validates_and_covers_both_languages() -> None:
    assert isinstance(GUARD.grenzen, GrenzenFile)
    ids = {r.id for r in GUARD.grenzen.rules}
    assert {"diagnosis", "dosing", "discontinue", "interaction", "valuation", "urgency"} <= ids
    for rule in GUARD.grenzen.rules:
        assert rule.patterns.get("de") and rule.patterns.get("en"), rule.id
        assert rule.examples.block.get("de") and rule.examples.block.get("en"), rule.id


@pytest.mark.parametrize(("rule_id", "lang", "text", "expect"), CASES)
def test_grenzen_examples(rule_id: str, lang: str, text: str, expect: str) -> None:
    found = {i.detail for i in GUARD.boundary_issues(text)}
    if expect == "block":
        assert rule_id in found, f"{rule_id}/{lang} not detected: {text}"
    else:
        assert not found, f"false positive {found} ({lang}): {text}"


def test_fixed_refusal_sentence_passes_the_guard() -> None:
    from app.core.thea.persona import REFUSAL

    for text in REFUSAL.values():
        assert GUARD.boundary_issues(text) == []


def test_number_check_tolerates_formats_and_masks_dates() -> None:
    facts = [fact("Q1", "5,9", "%"), fact("Q2", "128/82", "mmHg"), fact("Q3", "1.234", "U/l")]
    assert number_candidates("5,9") == {5.9} and 1234.0 in number_candidates("1.234")
    ok = (
        "Am 12.03.2026 lag der Wert bei 5.9 % [Q1], der Blutdruck bei 128/82 mmHg [Q2] "
        "und 1234 U/l [Q3] (Seite 2, 2026)."
    )
    assert number_issues(ok, facts, "") == []
    assert [i.detail for i in number_issues("Er lag bei 7,3 % [Q1].", facts, "")] == ["7,3"]
    assert number_issues("Du fragst nach 400 mg.", facts, "Darf ich 400 mg nehmen?") == []
    assert number_issues("Die letzten 3 Werte [Q1].", facts, "") == []


def test_reference_check() -> None:
    facts = [fact("Q1", "1"), fact("Q2", "2"), fact("Q3", "3")]
    assert ref_issues("Siehe [Q1–Q3] und [Q2, Q3].", facts) == []
    assert [i.detail for i in ref_issues("Siehe [Q4].", facts)] == ["Q4"]
    assert referenced_ids("A [Q1] B [Q2–Q3]") == ["Q1", "Q2", "Q3"]


def test_missing_catalog_falls_back_to_repository_copy(tmp_path: Path) -> None:
    (tmp_path / "thea").mkdir()
    (tmp_path / "thea" / "grenzen.yaml").write_text("schema: falsch\n", encoding="utf-8")
    guard = get_guard(tmp_path)
    assert guard.boundary_issues("Nimm 400 mg.")
    assert get_guard(tmp_path / "missing").boundary_issues("Das ist harmlos.")
