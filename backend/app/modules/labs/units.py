"""Lab-specific unit handling on top of the core (``app.core.observations``).

* case-sensitive spellings (``G/l`` = 10^9/L vs ``g/l`` = gram/L) are catalog unit aliases with ``exact: true``,
  resolved by the core ``normalize_unit``
* ``U`` vs ``[IU]`` equivalence for codes stored in international units (TSH, IgE, antibodies)
* conventional <-> SI unit systems per code (the observation catalog schema has no field for that)
* HbA1c NGSP (%) <-> IFCC (mmol/mol), which is not a pint conversion
* unit-aware choice between codes that share a printed name (:func:`unit_fit`, :func:`pick_by_unit`)
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from sqlalchemy.orm import Session

from app.core.observations.service import normalize_unit
from app.core.observations.units import convert

UnitSystem = Literal["conventional", "si"]

# code -> (conventional unit, SI unit). Only codes where the two systems differ in German reports
# ("konventionell" = how most German labs print it; electrolytes stay in mmol/l in both systems).
UNIT_SYSTEMS: dict[str, tuple[str, str]] = {
    "hb": ("g/dL", "mmol/L"),
    "glucose": ("mg/dL", "mmol/L"),
    "glucose_fasting": ("mg/dL", "mmol/L"),
    "hba1c": ("%", "mmol/mol"),
    "cholesterol_total": ("mg/dL", "mmol/L"),
    "hdl": ("mg/dL", "mmol/L"),
    "ldl": ("mg/dL", "mmol/L"),
    "non_hdl": ("mg/dL", "mmol/L"),
    "triglycerides": ("mg/dL", "mmol/L"),
    "creatinine": ("mg/dL", "umol/L"),
    "urine_creatinine": ("mg/dL", "mmol/L"),
    "urea": ("mg/dL", "mmol/L"),
    "uric_acid": ("mg/dL", "umol/L"),
    "bilirubin_total": ("mg/dL", "umol/L"),
    "bilirubin_direct": ("mg/dL", "umol/L"),
    "iron": ("ug/dL", "umol/L"),
    "zinc": ("ug/dL", "umol/L"),
    "ft4": ("ng/dL", "pmol/L"),
    "ft3": ("pg/mL", "pmol/L"),
    "vitamin_d25": ("ng/mL", "nmol/L"),
    "vitamin_b12": ("pg/mL", "pmol/L"),
    "folate": ("ng/mL", "nmol/L"),
    "folate_rbc": ("ng/mL", "nmol/L"),
    "testosterone": ("ng/mL", "nmol/L"),
    "estradiol": ("pg/mL", "pmol/L"),
    "progesterone": ("ng/mL", "nmol/L"),
    "cortisol": ("ug/dL", "nmol/L"),
    "dhea_s": ("ug/dL", "umol/L"),
    "albumin": ("g/dL", "g/L"),
    "total_protein": ("g/dL", "g/L"),
    "alpha1_abs": ("g/dL", "g/L"),
    "alpha2_abs": ("g/dL", "g/L"),
    "beta_abs": ("g/dL", "g/L"),
    "gamma_abs": ("g/dL", "g/L"),
    "crp": ("mg/dL", "mg/L"),
    "fibrinogen": ("mg/dL", "g/L"),
    "transferrin": ("mg/dL", "g/L"),
}

# codes reported as % or as count depending on the lab line ("Neutrophile 55 %" vs "Neutrophile 3,2 /nl"), for
# names the catalog gives only one of them. Names printed for several codes are shared aliases in the catalog
# instead ("Alpha-1-Globulin" in % and g/dl, "HbA1c" in % and mmol/mol); prepare_value picks by unit either way.
UNIT_SIBLINGS: dict[str, str] = {
    "neut_pct": "neut_abs",
    "lymph_pct": "lymph_abs",
    "mono_pct": "mono_abs",
    "eos_pct": "eos_abs",
    "baso_pct": "baso_abs",
    "albumin": "albumin_pct",
}
UNIT_SIBLINGS.update({v: k for k, v in list(UNIT_SIBLINGS.items())})

# units that are implicit when a report leaves the unit column empty
IMPLICIT_UNITS = frozenset({"1", "[pH]"})


@dataclass(frozen=True)
class CodeInfo:
    """Snapshot of an ``observation_code`` row (detached, cheap to pass around)."""

    id: str
    names: dict[str, str]
    panel: str | None
    canonical_unit: str | None
    molar_mass: float | None
    plausible_min: float | None
    plausible_max: float | None
    decimals: int | None
    value_type: str
    sort_order: int
    loinc: str | None

    def name(self, lang: str = "de") -> str:
        return self.names.get(lang) or self.names.get("de") or self.id

    def system_unit(self, system: UnitSystem | None) -> str | None:
        if system and self.id in UNIT_SYSTEMS:
            return UNIT_SYSTEMS[self.id][0 if system == "conventional" else 1]
        return self.canonical_unit


# --- HbA1c (Hoelzel W et al., Clin Chem 2004;50:166-174: NGSP = 0.09148 * IFCC + 2.152) ------------
# hba1c is stored in % (NGSP), hba1c_ifcc in mmol/mol as printed; both convert with the master equation.
HBA1C_CODES = frozenset({"hba1c", "hba1c_ifcc"})


def _hba1c(value: float, from_unit: str, to_unit: str) -> float | None:
    if from_unit == "%" and to_unit == "mmol/mol":
        return (value - 2.152) / 0.09148
    if from_unit == "mmol/mol" and to_unit == "%":
        return value * 0.09148 + 2.152
    return None


def convert_for(code: CodeInfo | None, value: float, from_unit: str | None, to_unit: str | None) -> float | None:
    """Convert a value of ``code`` between units (molar mass from the catalog, HbA1c special case)."""
    if from_unit is None or to_unit is None:
        return None
    if from_unit == to_unit:
        return value
    if code is not None and code.id in HBA1C_CODES:
        special = _hba1c(value, from_unit, to_unit)
        if special is not None:
            return special
    result = convert(value, from_unit, to_unit, code.molar_mass if code else None)
    if result is None or math.isnan(result) or math.isinf(result):
        return None
    return result


def unit_decimals(code: CodeInfo | None, unit: str | None) -> int | None:
    """Display decimals for ``code`` in ``unit``: the catalog value for the canonical unit, otherwise shifted
    by the order of magnitude of the conversion factor (glucose mg/dL 0 -> mmol/L 1, creatinine 2 -> µmol/L 0)."""
    if code is None or code.decimals is None or unit is None:
        return None
    if unit == code.canonical_unit or not code.canonical_unit:
        return code.decimals
    if code.id in HBA1C_CODES and unit in ("mmol/mol", "%"):
        return 0 if unit == "mmol/mol" else 1
    factor = convert_for(code, 1.0, code.canonical_unit, unit)
    if not factor or factor <= 0:
        return code.decimals
    return max(0, min(4, code.decimals + round(-math.log10(factor))))


def round_to(value: float | None, decimals: int | None) -> float | None:
    if value is None or decimals is None:
        return value
    return round(value, decimals)


def convertible(code: CodeInfo, unit: str | None) -> bool:
    if not code.canonical_unit:
        return unit is None
    return unit is not None and convert_for(code, 1.0, unit, code.canonical_unit) is not None


def _iu_variant(unit: str, canonical: str) -> str | None:
    if "[IU]" in canonical and "[IU]" not in unit and "U" in unit:
        return unit.replace("U", "[IU]", 1)
    if "[IU]" not in canonical and "[IU]" in unit:
        return unit.replace("[IU]", "U", 1)
    return None


def lab_unit(session: Session, raw_unit: str | None, code: CodeInfo | None) -> str | None:
    """Raw unit as printed -> UCUM, aware of the code (implicit units, ``U``/``[IU]``)."""
    text = (raw_unit or "").strip()
    if not text:
        if code is not None and code.canonical_unit in IMPLICIT_UNITS:
            return code.canonical_unit
        return None
    unit = normalize_unit(session, text)
    if code is None or not code.canonical_unit or unit is None:
        return unit
    if convertible(code, unit):
        return unit
    variant = _iu_variant(unit, code.canonical_unit)
    if variant and convertible(code, variant):
        return variant
    return unit


# --- several codes for one printed name --------------------------------------------------------------
@dataclass(frozen=True)
class CodeCandidate:
    """A code matched by the printed name, with the printed unit as UCUM for that code (:func:`lab_unit`)."""

    info: CodeInfo
    unit: str | None
    learned: bool = False  # matched through a user alias (learned from a review correction)


def unit_fit(code: CodeInfo, unit: str | None) -> int | None:
    """How well a printed unit fits ``code``: 2 = it is the canonical unit, 1 = convertible to it, 0 = the code has
    no unit to compare with (text values), ``None`` = it does not fit."""
    if not code.canonical_unit:
        return 0
    if unit is None:
        return None
    if unit == code.canonical_unit:
        return 2
    return 1 if convertible(code, unit) else None


def pick_by_unit(candidates: Iterable[CodeCandidate]) -> CodeCandidate | None:
    """The candidate the printed unit fits best: learned aliases first (unless their unit contradicts the print),
    then the canonical unit as printed before a mere conversion (``HbA1c`` in mmol/mol -> ``hba1c_ifcc`` rather
    than ``hba1c`` in %), then the given order. ``None`` = the unit fits none of them."""
    best: CodeCandidate | None = None
    best_rank: tuple[bool, int] | None = None
    for candidate in candidates:
        fit = unit_fit(candidate.info, candidate.unit)
        if fit is None:
            continue
        rank = (candidate.learned, fit)
        if best_rank is None or rank > best_rank:
            best, best_rank = candidate, rank
    return best


def to_canonical(code: CodeInfo | None, value: float | None, unit: str | None) -> tuple[float | None, str | None]:
    if code is None or value is None or not code.canonical_unit:
        return None, None
    converted = convert_for(code, value, unit, code.canonical_unit)
    return (converted, code.canonical_unit) if converted is not None else (None, None)


def plausible_check(code: CodeInfo | None, unit: str | None):
    """Callback ``value -> bool | None`` for :func:`normalize.parse_number` (``None`` = cannot tell)."""

    def check(value: float) -> bool | None:
        if code is None or (code.plausible_min is None and code.plausible_max is None):
            return None
        canonical, _ = to_canonical(code, value, unit)
        if canonical is None:
            return None
        if code.plausible_min is not None and canonical < code.plausible_min:
            return False
        return not (code.plausible_max is not None and canonical > code.plausible_max)

    return check
