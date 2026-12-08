"""Small builders for engine tests (synthetic rules, no files)."""

from __future__ import annotations

from datetime import date
from typing import Any

from app.modules.checkups.catalog import CatalogRule, CheckupRule
from app.modules.checkups.engine import EntryFact, Precision

URL = "https://example.org/synthetic-rule"


def rule(
    rule_id: str = "test_rule",
    *,
    valid_from: date | None = None,
    valid_until: date | None = None,
    **fields: Any,
) -> CatalogRule:
    data: dict[str, Any] = {"id": rule_id, "names": {"de": "Testregel", "en": "Test rule"}, "source_url": URL}
    data.update(fields)
    return CatalogRule(
        rule=CheckupRule.model_validate(data),
        file="test.yaml",
        source="synthetic",
        authority="TEST",
        valid_from=valid_from,
        valid_until=valid_until,
    )


def entry(day: date, precision: Precision = "day", entry_id: str | None = None) -> EntryFact:
    return EntryFact(id=entry_id or f"e{day.isoformat()}", done_on=day, precision=precision)
