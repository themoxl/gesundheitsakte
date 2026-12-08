"""Immunization catalog (``catalog/immunizations/*.yaml``, schema ``immunizations/v1``).

Targets (diseases), products (trade names -> targets) and rules (STIKO-based boosters and age windows),
each rule with source, validity and ``needs_review``. Loaded at startup and re-read when a file changes.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.catalog import CatalogError, catalog_files, load_catalog
from app.text import normalize_key

log = logging.getLogger(__name__)

SLUG = r"^[a-z][a-z0-9_]*$"
DEFAULT_DUE_SOON_DAYS = 60


class Names(BaseModel):
    de: str
    en: str

    def get(self, lang: str) -> str:
        return self.en if lang == "en" else self.de


class AgeRange(BaseModel):
    min: int | None = Field(default=None, ge=0, le=130)
    max: int | None = Field(default=None, ge=0, le=130)


class Interval(BaseModel):
    years: int = Field(default=0, ge=0, le=100)
    months: int = Field(default=0, ge=0, le=1200)

    @model_validator(mode="after")
    def _positive(self) -> Interval:
        if self.years == 0 and self.months == 0:
            raise ValueError("interval must be positive")
        return self


class TargetEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=SLUG)
    names: Names
    aliases: list[str] = Field(default_factory=list)


class ProductEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=SLUG)
    names: Names
    aliases: list[str] = Field(default_factory=list)
    targets: list[str] = Field(min_length=1)


class RuleEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=SLUG)
    names: Names
    kind: Literal["booster", "window"] | None = None
    targets: list[str] = Field(min_length=1)
    age: AgeRange = Field(default_factory=AgeRange)
    interval: Interval | None = None
    doses: int | None = Field(default=None, ge=1, le=10)
    notes: Names | None = None
    source_url: str | None = None
    needs_review: bool | None = None
    valid_from: date | None = None
    valid_until: date | None = None

    @model_validator(mode="after")
    def _kind(self) -> RuleEntry:
        if self.kind is None:
            self.kind = "booster" if self.interval is not None else "window"
        if self.kind == "booster" and self.interval is None:
            raise ValueError("booster rules need an interval")
        if self.kind == "window" and (self.doses is None or self.age.min is None):
            raise ValueError("window rules need doses and age.min")
        return self


class ImmunizationCatalogFile(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    schema_: Literal["immunizations/v1"] = Field(alias="schema")
    source: str = Field(min_length=1)
    source_url: str | None = None
    valid_from: date
    valid_until: date | None = None
    needs_review: bool = False
    due_soon_days: int | None = Field(default=None, ge=0, le=365)
    targets: list[TargetEntry] = Field(default_factory=list)
    products: list[ProductEntry] = Field(default_factory=list)
    rules: list[RuleEntry] = Field(default_factory=list)


@dataclass(frozen=True)
class Target:
    id: str
    names: Names
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class Product:
    id: str
    names: Names
    aliases: tuple[str, ...]
    targets: tuple[str, ...]


@dataclass(frozen=True)
class Rule:
    id: str
    names: Names
    kind: Literal["booster", "window"]
    targets: tuple[str, ...]
    age_min: int | None
    age_max: int | None
    interval_years: int
    interval_months: int
    doses: int | None
    notes: Names | None
    source: str
    source_url: str | None
    needs_review: bool
    valid_from: date
    valid_until: date | None

    def active_on(self, day: date) -> bool:
        return self.valid_from <= day and (self.valid_until is None or day <= self.valid_until)


@dataclass
class ImmunizationCatalog:
    targets: dict[str, Target] = field(default_factory=dict)
    products: dict[str, Product] = field(default_factory=dict)
    rules: dict[str, Rule] = field(default_factory=dict)
    due_soon_days: int = DEFAULT_DUE_SOON_DAYS
    sources: list[str] = field(default_factory=list)
    _product_index: dict[str, str] = field(default_factory=dict)
    _target_index: dict[str, str] = field(default_factory=dict)

    @property
    def loaded(self) -> bool:
        return bool(self.targets)

    def match_product(self, name: str | None) -> Product | None:
        """Trade name as recorded -> product (normalised exact match on names and aliases)."""
        if not name:
            return None
        key = normalize_key(name)
        product_id = self._product_index.get(key)
        if product_id is None:
            # "Boostrix 0,5 ml" / "Priorix (Masern ...)" -> try the longest known prefix
            candidates = [k for k in self._product_index if key.startswith(k + " ") or key.startswith(k + "(")]
            if candidates:
                product_id = self._product_index[max(candidates, key=len)]
        return self.products.get(product_id) if product_id else None

    def match_target(self, name: str) -> Target | None:
        target_id = self._target_index.get(normalize_key(name))
        return self.targets.get(target_id) if target_id else None

    def target_name(self, target_id: str, lang: str = "de") -> str:
        target = self.targets.get(target_id)
        return target.names.get(lang) if target else target_id


def build_catalog(files: list[tuple[Path, ImmunizationCatalogFile]]) -> ImmunizationCatalog:
    """Merge validated files; raises :class:`CatalogError` on duplicates or unknown references."""
    catalog = ImmunizationCatalog()
    pending_refs: list[tuple[Path, str, list[str]]] = []
    for path, data in files:
        catalog.sources.append(data.source)
        if data.due_soon_days is not None:
            catalog.due_soon_days = data.due_soon_days
        for target in data.targets:
            if target.id in catalog.targets:
                raise CatalogError(path, f"target {target.id!r} defined twice")
            catalog.targets[target.id] = Target(target.id, target.names, tuple(target.aliases))
        for product in data.products:
            if product.id in catalog.products:
                raise CatalogError(path, f"product {product.id!r} defined twice")
            catalog.products[product.id] = Product(
                product.id, product.names, tuple(product.aliases), tuple(product.targets)
            )
            pending_refs.append((path, f"product {product.id}", product.targets))
        for rule in data.rules:
            if rule.id in catalog.rules:
                raise CatalogError(path, f"rule {rule.id!r} defined twice")
            assert rule.kind is not None
            catalog.rules[rule.id] = Rule(
                id=rule.id,
                names=rule.names,
                kind=rule.kind,
                targets=tuple(rule.targets),
                age_min=rule.age.min,
                age_max=rule.age.max,
                interval_years=rule.interval.years if rule.interval else 0,
                interval_months=rule.interval.months if rule.interval else 0,
                doses=rule.doses,
                notes=rule.notes,
                source=data.source,
                source_url=rule.source_url or data.source_url,
                needs_review=data.needs_review if rule.needs_review is None else rule.needs_review,
                valid_from=rule.valid_from or data.valid_from,
                valid_until=rule.valid_until or data.valid_until,
            )
            pending_refs.append((path, f"rule {rule.id}", rule.targets))
    for path, owner, targets in pending_refs:
        unknown = [t for t in targets if t not in catalog.targets]
        if unknown:
            raise CatalogError(path, f"{owner}: unknown targets {unknown}")
    for product in catalog.products.values():
        for alias in (product.names.de, product.names.en, *product.aliases):
            key = normalize_key(alias)
            other = catalog._product_index.get(key)
            if other is not None and other != product.id:
                raise CatalogError(Path("products"), f"alias {alias!r} used by {other!r} and {product.id!r}")
            catalog._product_index[key] = product.id
    for target in catalog.targets.values():
        for alias in (target.id, target.names.de, target.names.en, *target.aliases):
            catalog._target_index.setdefault(normalize_key(alias), target.id)
    return catalog


def load(catalog_dir: Path) -> ImmunizationCatalog:
    files = load_catalog(catalog_dir, "immunizations", ImmunizationCatalogFile)
    return build_catalog([(f.path, f.data) for f in files])


_lock = threading.Lock()
_cache: dict[Path, tuple[tuple[tuple[str, float], ...], ImmunizationCatalog]] = {}
_current: ImmunizationCatalog = ImmunizationCatalog()


def _signature(catalog_dir: Path) -> tuple[tuple[str, float], ...]:
    return tuple((p.name, p.stat().st_mtime) for p in catalog_files(catalog_dir, "immunizations"))


def get_catalog(catalog_dir: Path) -> ImmunizationCatalog:
    """Cached catalog for ``catalog_dir`` (re-read when a file changes; broken files -> empty + log)."""
    global _current
    key = catalog_dir.resolve()
    signature = _signature(key)
    with _lock:
        cached = _cache.get(key)
        if cached is not None and cached[0] == signature:
            _current = cached[1]
            return cached[1]
    try:
        catalog = load(key)
    except CatalogError as exc:
        log.error("Immunization catalog invalid: %s", exc)
        catalog = ImmunizationCatalog()
    with _lock:
        _cache[key] = (signature, catalog)
        _current = catalog
    return catalog


def current_catalog() -> ImmunizationCatalog:
    """Catalog of the most recently started app (for code paths without settings, e.g. capture normalize)."""
    return _current
