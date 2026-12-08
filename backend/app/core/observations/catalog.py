"""Observation catalog: ``catalog/observations/*.yaml`` -> ``observation_code``, ``code_alias``, ``unit_alias``.

Schema ``observations/v1`` (documented in catalog/README.md)::

    schema: observations/v1
    category: laboratory            # default category of the codes in this file
    panel: blutbild                 # optional default panel
    source: "LOINC 2.78; Labor-Aliase aus Befunden 2013-2026"
    codes:
      - id: hb                      # slug ^[a-z][a-z0-9_]*$
        loinc: "718-7"
        names: {de: Hämoglobin, en: Hemoglobin}
        canonical_unit: g/dL        # UCUM
        molar_mass: null            # g/mol (mass <-> molar conversion)
        plausible: {min: 3, max: 25}
        decimals: 1
        value_type: quantity        # quantity | text | ordinal
        sort_order: 10
        aliases: {de: [Hb, HGB], en: [Haemoglobin]}
    units:
      - {raw: "g/dl", ucum: "g/dL"}

The loader upserts codes (``source=catalog``), replaces the *catalog* aliases of each code (user aliases are
kept) and upserts unit aliases. It runs at startup; ``app catalog-check`` validates without writing.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.catalog import CatalogError, catalog_files, load_file
from app.core.observations.models import CodeAlias, ObservationCode, UnitAlias
from app.text import normalize_key

log = logging.getLogger(__name__)

SLUG_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
LOINC_RE = re.compile(r"^(\d{1,7}-\d|X[A-Za-z0-9_-]{1,15})$")  # official code or own X-prefixed code


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Plausible(_Strict):
    min: float | None = None
    max: float | None = None


class CatalogCode(_Strict):
    id: str
    loinc: str | None = None
    names: dict[Literal["de", "en"], str]
    canonical_unit: str | None = None
    molar_mass: float | None = None
    plausible: Plausible | None = None
    decimals: int | None = None
    value_type: Literal["quantity", "text", "ordinal"] = "quantity"
    category: str | None = None
    panel: str | None = None
    sort_order: int | None = None
    description: dict[Literal["de", "en"], str] | None = None
    aliases: dict[str, list[str]] = Field(default_factory=dict)

    @field_validator("id")
    @classmethod
    def _slug(cls, value: str) -> str:
        if not SLUG_RE.match(value):
            raise ValueError("id must be a slug (lowercase letters, digits, underscore)")
        return value

    @field_validator("loinc")
    @classmethod
    def _loinc(cls, value: str | None) -> str | None:
        if value is not None and not LOINC_RE.match(value):
            raise ValueError("loinc must look like 1234-5 (own codes: X-prefix)")
        return value

    @field_validator("names")
    @classmethod
    def _names(cls, value: dict[str, str]) -> dict[str, str]:
        if "de" not in value or "en" not in value:
            raise ValueError("names needs de and en")
        return value


class CatalogUnit(_Strict):
    raw: str
    ucum: str
    # exact = case-sensitive spelling, matched before the normalised (case-insensitive) aliases: "G/l" (giga per
    # litre, cell counts) must not become "g/l" (gram per litre)
    exact: bool = False


class ObservationCatalogFile(_Strict):
    schema_: Literal["observations/v1"] = Field(alias="schema")
    category: Literal["laboratory", "vital-signs", "activity", "survey", "other"]
    panel: str | None = None
    source: str
    codes: list[CatalogCode] = Field(default_factory=list)
    units: list[CatalogUnit] = Field(default_factory=list)


def validate_catalog(catalog_dir: Path) -> list[tuple[Path, ObservationCatalogFile]]:
    """Parse all files and check cross-file uniqueness of code ids. Raises :class:`CatalogError`."""
    files = [(path, load_file(path, ObservationCatalogFile)) for path in catalog_files(catalog_dir, "observations")]
    seen: dict[str, Path] = {}
    for path, data in files:
        for code in data.codes:
            if code.id in seen:
                raise CatalogError(path, f"code {code.id!r} already defined in {seen[code.id].name}")
            seen[code.id] = path
    return files


def load_observation_catalog(session: Session, catalog_dir: Path) -> dict[str, int]:
    """Upsert the catalog into the database (caller commits). Returns counts."""
    files = validate_catalog(catalog_dir)
    counts = {"files": len(files), "codes": 0, "aliases": 0, "units": 0}
    for order_base, (path, data) in enumerate(files):
        for index, item in enumerate(data.codes):
            code = session.get(ObservationCode, item.id)
            if code is None:
                code = ObservationCode(id=item.id)
                session.add(code)
            code.category = item.category or data.category
            code.loinc = item.loinc
            code.names = {str(k): v for k, v in item.names.items()}
            code.canonical_unit = item.canonical_unit
            code.molar_mass = item.molar_mass
            code.plausible_min = item.plausible.min if item.plausible else None
            code.plausible_max = item.plausible.max if item.plausible else None
            code.decimals = item.decimals
            code.value_type = item.value_type
            code.panel = item.panel or data.panel
            code.sort_order = item.sort_order if item.sort_order is not None else order_base * 1000 + index
            code.description = {str(k): v for k, v in item.description.items()} if item.description else None
            code.source = "catalog"
            code.catalog_file = path.name
            session.flush()
            session.execute(delete(CodeAlias).where(CodeAlias.code_id == item.id, CodeAlias.source == "catalog"))
            user_aliases = set(session.scalars(select(CodeAlias.alias).where(CodeAlias.code_id == item.id)))
            wanted: dict[str, tuple[str, str | None]] = {}
            for lang, name in item.names.items():
                wanted.setdefault(normalize_key(name), (name, lang))
            wanted.setdefault(normalize_key(item.id), (item.id, None))
            for lang, aliases in item.aliases.items():
                for alias in aliases:
                    wanted.setdefault(normalize_key(alias), (alias, lang))
            for key, (display, lang) in wanted.items():
                if key and key not in user_aliases:
                    session.add(CodeAlias(code_id=item.id, alias=key, display=display, lang=lang, source="catalog"))
                    counts["aliases"] += 1
            counts["codes"] += 1
        for unit in data.units:
            raw = unit.raw.strip() if unit.exact else normalize_key(unit.raw)
            row = session.scalar(select(UnitAlias).where(UnitAlias.raw == raw, UnitAlias.exact.is_(unit.exact)))
            if row is None:
                session.add(UnitAlias(raw=raw, ucum=unit.ucum, source="catalog", exact=unit.exact))
            elif row.source == "catalog":
                row.ucum = unit.ucum
            counts["units"] += 1
        session.flush()
    return counts
