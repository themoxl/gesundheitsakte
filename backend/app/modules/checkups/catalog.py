"""Checkup catalog (``catalog/checkups/*.yaml``, schema ``checkups/v1``): strict models + cached loader.

The schema is a superset of the sketch in ``catalog/README.md``; the full description lives in
``catalog/checkups/README.md``. Loading is lazy and cached per catalog directory (invalidated when a file
changes), so tests can write YAML files after the app was created.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from dateutil.relativedelta import relativedelta
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.catalog import CatalogError, catalog_files, load_catalog

log = logging.getLogger(__name__)

SUBDIR = "checkups"
SLUG = r"^[a-z][a-z0-9_]*$"

Sex = Literal["any", "female", "male"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class I18nText(_Strict):
    de: str = Field(min_length=1)
    en: str = Field(min_length=1)

    def get(self, lang: str) -> str:
        return self.en if lang == "en" else self.de


class AgeRange(_Strict):
    """Completed years, both ends inclusive: ``{min: 18, max: 34}`` = from the 18th birthday up to the day
    before the 35th birthday. ``max: null`` = open end."""

    min: int | None = Field(default=None, ge=0, le=130)
    max: int | None = Field(default=None, ge=0, le=130)

    @model_validator(mode="after")
    def _order(self) -> AgeRange:
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError("age.min must not be greater than age.max")
        return self


class Offset(_Strict):
    """Offset from the date of birth (calendar arithmetic, 29 Feb -> 28 Feb)."""

    years: int = Field(default=0, ge=0, le=130)
    months: int = Field(default=0, ge=0, le=1200)
    weeks: int = Field(default=0, ge=0, le=520)
    days: int = Field(default=0, ge=0, le=3660)

    def apply(self, birth: date) -> date:
        return birth + relativedelta(years=self.years, months=self.months, weeks=self.weeks, days=self.days)


class AgeWindow(_Strict):
    """Children's examination window relative to birth: ``from`` inclusive, ``to`` exclusive.

    Ordinal wording of the Kinder-Richtlinie converts as: "n. Lebenstag" starts at ``days: n-1`` (day of
    birth = 1st day of life), "n. Lebenswoche" at ``weeks: n-1``, "n. Lebensmonat" at ``months: n-1``.
    """

    start: Offset = Field(alias="from")
    end: Offset = Field(alias="to")
    label: I18nText | None = None

    def dates(self, birth: date) -> tuple[date, date]:
        return self.start.apply(birth), self.end.apply(birth)

    @model_validator(mode="after")
    def _order(self) -> AgeWindow:
        reference = date(2000, 1, 31)  # arbitrary birth date, only for ordering
        start, end = self.dates(reference)
        if end <= start:
            raise ValueError("window 'to' must be after 'from'")
        return self


class OnceInterval(_Strict):
    """Once within the age range (Check-up 18-34)."""

    type: Literal["once"]


class EveryNYearsInterval(_Strict):
    """Every ``years`` years after the last one; optionally at most ``max_count`` times (Koloskopie)."""

    type: Literal["every_n_years"]
    years: int = Field(ge=1, le=50)
    max_count: int | None = Field(default=None, ge=1, le=50)


class PerCalendarYearInterval(_Strict):
    """Once per calendar year (Zahn-Kontrolle ab 18)."""

    type: Literal["per_calendar_year"]


class PerHalfYearInterval(_Strict):
    """Once per calendar half-year (Jan-Jun, Jul-Dec; Individualprophylaxe unter 18)."""

    type: Literal["per_half_year"]


class CalendarYearGapInterval(_Strict):
    """Next one earliest on 1 January of (year of the last one + ``calendar_years``) - KFE-RL §29
    Hautkrebs-Screening: "jedes zweite Jahr, frühestens nach Ablauf des auf die letzte Untersuchung
    folgenden Kalenderjahres" -> ``calendar_years: 2``."""

    type: Literal["calendar_year_gap"]
    calendar_years: int = Field(default=2, ge=1, le=10)


class ChildWindowInterval(_Strict):
    """One examination inside a window after birth (U1-U9, J1); uses ``window`` (+ optional ``tolerance``)."""

    type: Literal["child_window"]


Interval = Annotated[
    OnceInterval
    | EveryNYearsInterval
    | PerCalendarYearInterval
    | PerHalfYearInterval
    | CalendarYearGapInterval
    | ChildWindowInterval,
    Field(discriminator="type"),
]
IntervalType = Literal[
    "once", "every_n_years", "per_calendar_year", "per_half_year", "calendar_year_gap", "child_window"
]


class CheckupRule(_Strict):
    id: str = Field(pattern=SLUG, max_length=64)
    names: I18nText
    group: str | None = Field(default=None, pattern=SLUG, max_length=32)  # adult | cancer | child | dental ...
    sex: Sex = "any"
    age: AgeRange | None = None
    window: AgeWindow | None = None
    tolerance: AgeWindow | None = None
    interval: Interval
    source_url: str = Field(pattern=r"^https://", max_length=500)
    authority: str | None = Field(default=None, max_length=60)  # short label, e.g. "G-BA"; default: file
    notes: I18nText | None = None
    needs_review: bool = False  # true = not verified against the original source
    valid_from: date | None = None
    valid_until: date | None = None
    start_unknown: bool = False  # decided, but the start date is not known yet -> never due
    review_by: date | None = None  # e.g. G-BA must review the rule by this date (the rule stays valid)

    @model_validator(mode="after")
    def _consistency(self) -> CheckupRule:
        if isinstance(self.interval, ChildWindowInterval):
            if self.window is None:
                raise ValueError("child_window rules need 'window'")
            if self.age is not None:
                raise ValueError("child_window rules use 'window' instead of 'age'")
        elif self.window is not None or self.tolerance is not None:
            raise ValueError("'window'/'tolerance' are only allowed for child_window rules")
        if self.valid_from and self.valid_until and self.valid_from > self.valid_until:
            raise ValueError("valid_from must not be after valid_until")
        return self


class BonusLevel(_Strict):
    years: int = Field(ge=0, le=100)
    percent: int = Field(ge=0, le=100)


class SourceLink(_Strict):
    label: str = Field(min_length=1, max_length=120)
    url: str = Field(pattern=r"^https://", max_length=500)


class BonusConfig(_Strict):
    """Zahn-Bonusheft (§55 SGB V): which rules count, levels, exempt years, tolerated gaps."""

    rules: list[str] = Field(min_length=1)
    adult_age: int = Field(default=18, ge=0, le=30)  # before the year of this birthday: one per half-year
    levels: list[BonusLevel] = Field(min_length=1)
    exempt_years: list[int] = Field(default_factory=list)  # a missing year here is not a gap (2020)
    tolerated_gaps: int = Field(default=0, ge=0, le=5)  # further gaps that do not break the streak
    sources: list[SourceLink] = Field(min_length=1)
    notes: I18nText | None = None
    unverified_notes: list[I18nText] = Field(default_factory=list)  # shown only, never applied
    needs_review: bool = False

    @model_validator(mode="after")
    def _levels(self) -> BonusConfig:
        years = [level.years for level in self.levels]
        if years != sorted(years) or len(set(years)) != len(years) or years[0] != 0:
            raise ValueError("bonus.levels must start at years: 0 and be strictly ascending")
        return self


class CheckupCatalogFile(_Strict):
    schema_: Literal["checkups/v1"] = Field(alias="schema")
    source: str = Field(min_length=1)
    authority: str | None = Field(default=None, max_length=60)
    valid_from: date
    valid_until: date | None = None
    rules: list[CheckupRule] = Field(default_factory=list)
    bonus: BonusConfig | None = None


@dataclass(frozen=True)
class CatalogRule:
    """A rule together with the context of its file (source, effective validity)."""

    rule: CheckupRule
    file: str
    source: str
    authority: str
    valid_from: date | None
    valid_until: date | None

    @property
    def id(self) -> str:
        return self.rule.id

    def name(self, lang: str) -> str:
        return self.rule.names.get(lang)


@dataclass(frozen=True)
class Catalog:
    rules: dict[str, CatalogRule] = field(default_factory=dict)  # insertion order = file order
    bonus: BonusConfig | None = None
    files: tuple[str, ...] = ()

    def get(self, rule_id: str | None) -> CatalogRule | None:
        return self.rules.get(rule_id) if rule_id else None


def _latest(*values: date | None) -> date | None:
    present = [v for v in values if v is not None]
    return max(present) if present else None


def _earliest(*values: date | None) -> date | None:
    present = [v for v in values if v is not None]
    return min(present) if present else None


def build_catalog(files: list[tuple[str, CheckupCatalogFile]]) -> Catalog:
    """Merge validated files; raises ``ValueError`` for duplicate ids or a dangling bonus config."""
    rules: dict[str, CatalogRule] = {}
    bonus: BonusConfig | None = None
    for name, data in files:
        authority = data.authority or data.source
        for rule in data.rules:
            if rule.id in rules:
                raise ValueError(f"{name}: duplicate rule id {rule.id!r} (also in {rules[rule.id].file})")
            rules[rule.id] = CatalogRule(
                rule=rule,
                file=name,
                source=data.source,
                authority=rule.authority or authority,
                valid_from=_latest(data.valid_from, rule.valid_from),
                valid_until=_earliest(data.valid_until, rule.valid_until),
            )
        if data.bonus is not None:
            if bonus is not None:
                raise ValueError(f"{name}: 'bonus' is defined in more than one file")
            bonus = data.bonus
    if bonus is not None:
        missing = [rule_id for rule_id in bonus.rules if rule_id not in rules]
        if missing:
            raise ValueError(f"bonus.rules reference unknown rules: {', '.join(missing)}")
    return Catalog(rules=rules, bonus=bonus, files=tuple(name for name, _ in files))


def validate_catalog(catalog_dir: Path) -> Catalog:
    """Load without cache; raises :class:`CatalogError` (used by tests and the CLI check)."""
    loaded = load_catalog(catalog_dir, SUBDIR, CheckupCatalogFile)
    try:
        return build_catalog([(f.path.name, f.data) for f in loaded])
    except ValueError as exc:
        raise CatalogError(catalog_dir / SUBDIR, str(exc)) from exc


_lock = threading.Lock()
_cache: dict[Path, tuple[tuple[tuple[str, int, int], ...], Catalog]] = {}
_rule_names: dict[str, I18nText] = {}


def _signature(catalog_dir: Path) -> tuple[tuple[str, int, int], ...]:
    signature = []
    for path in catalog_files(catalog_dir, SUBDIR):
        stat = path.stat()
        signature.append((path.name, stat.st_mtime_ns, stat.st_size))
    return tuple(signature)


def get_catalog(catalog_dir: Path) -> Catalog:
    """Cached catalog of ``catalog_dir`` (reloaded when a file changes). Raises :class:`CatalogError`."""
    key = Path(catalog_dir).resolve()
    signature = _signature(key)
    with _lock:
        cached = _cache.get(key)
        if cached is not None and cached[0] == signature:
            return cached[1]
    catalog = validate_catalog(key)
    with _lock:
        _cache[key] = (signature, catalog)
        _rule_names.update({rule_id: item.rule.names for rule_id, item in catalog.rules.items()})
    return catalog


def known_rule_name(rule_id: str | None, lang: str = "de") -> str | None:
    """Name of a rule from any catalog loaded so far (for labels where no session is available)."""
    names = _rule_names.get(rule_id or "")
    return names.get(lang) if names else None
