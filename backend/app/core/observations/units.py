"""Unit conversion for UCUM strings via pint (plan.md §6 "Einheiten").

``convert(value, "mg/dL", "mmol/L", molar_mass=180.16)`` -> float or ``None`` if not convertible.
German spellings are mapped to UCUM first via the ``unit_alias`` table (:func:`service.normalize_unit`).
"""

from __future__ import annotations

import re
import tokenize
from functools import lru_cache

import pint

_BRACKETS = {
    "mm[Hg]": "mmHg",
    "[degF]": "degF",
    "[lb_av]": "lb",
    "[in_i]": "inch",
    "[ft_i]": "foot",
    "[iU]": "IU",
    "[IU]": "IU",
}
_OFFSET = {"Cel": "degC", "[degF]": "degF"}


@lru_cache(maxsize=1)
def registry() -> pint.UnitRegistry:
    ureg = pint.UnitRegistry(autoconvert_offset_to_baseunit=True)
    ureg.define("IU = [international_unit]")
    return ureg


def ucum_to_pint(ucum: str) -> str:
    """Translate a UCUM unit into a pint expression (subset sufficient for labs and vitals)."""
    text = ucum.strip()
    if text in _OFFSET:
        return _OFFSET[text]
    for source, target in _BRACKETS.items():
        text = text.replace(source, target)
    text = re.sub(r"\{[^{}]*\}", "1", text)  # UCUM annotations are dimensionless: mL/min/{1.73_m2} -> mL/min/1
    if text in ("1", ""):
        return "dimensionless"
    text = text.replace("%", "percent")
    text = re.sub(r"(?<=[A-Za-z])(-?\d+)\b", r"**\1", text)  # m2 -> m**2 (before 10*n -> 1en)
    text = re.sub(r"10\*(-?\d+)", r"1e\1", text)  # 10*3/uL -> 1e3/uL
    if text.startswith("/"):
        text = "1" + text
    return text


def convert(value: float, from_unit: str, to_unit: str, molar_mass: float | None = None) -> float | None:
    """Convert ``value`` between UCUM units; mass <-> molar concentrations need ``molar_mass`` (g/mol)."""
    if from_unit == to_unit:
        return value
    ureg = registry()
    try:
        if from_unit in _OFFSET or to_unit in _OFFSET:
            return float(ureg.Quantity(value, ucum_to_pint(from_unit)).to(ucum_to_pint(to_unit)).magnitude)
        source = value * ureg.parse_expression(ucum_to_pint(from_unit))
        target = ureg.parse_expression(ucum_to_pint(to_unit))
    except (pint.errors.PintError, tokenize.TokenError, SyntaxError, AttributeError, ValueError, TypeError):
        return None  # unparsable unit text is "not convertible", never an error
    candidates = [source]
    if molar_mass:
        mm = molar_mass * ureg.parse_expression("g/mol")
        candidates += [source / mm, source * mm]
    for candidate in candidates:
        try:
            ratio = (candidate / target).to("dimensionless")
        except pint.errors.DimensionalityError:
            continue
        return float(ratio.magnitude)
    return None
