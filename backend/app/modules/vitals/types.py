"""Vital types shown by the module. A type is either a single observation code (weight, temperature ...) or
the blood-pressure panel (systolic + diastolic + optional pulse joined by ``observation.group_id``).

Codes come from ``catalog/observations/vitals.yaml``; this file only names the types and their components.
"""

from __future__ import annotations

from dataclasses import dataclass, field

BP_PANEL_CODE = "blood_pressure"
SYSTOLIC = "bp_systolic"
DIASTOLIC = "bp_diastolic"
HEART_RATE = "heart_rate"


@dataclass(frozen=True)
class Component:
    key: str  # "value", "systolic", "diastolic", "pulse"
    code: str
    required: bool = True


@dataclass(frozen=True)
class VitalType:
    slug: str  # URL segment and API "type"
    code: str  # primary code (panel code for blood pressure)
    unit: str  # UCUM display unit (= canonical unit of the primary component)
    components: tuple[Component, ...] = field(default_factory=tuple)
    icon: str = "activity"
    order: int = 100

    @property
    def is_panel(self) -> bool:
        return len(self.components) > 1

    @property
    def primary(self) -> Component:
        return self.components[0]

    @property
    def codes(self) -> list[str]:
        return [c.code for c in self.components]

    def component(self, key: str) -> Component | None:
        return next((c for c in self.components if c.key == key), None)


def _single(slug: str, code: str, unit: str, icon: str, order: int) -> VitalType:
    return VitalType(slug=slug, code=code, unit=unit, components=(Component("value", code),), icon=icon, order=order)


VITAL_TYPES: dict[str, VitalType] = {
    t.slug: t
    for t in (
        VitalType(
            slug="bp",
            code=BP_PANEL_CODE,
            unit="mm[Hg]",
            components=(
                Component("systolic", SYSTOLIC),
                Component("diastolic", DIASTOLIC),
                Component("pulse", HEART_RATE, required=False),
            ),
            icon="heart",
            order=10,
        ),
        _single("pulse", HEART_RATE, "/min", "activity", 20),
        _single("resting_pulse", "heart_rate_resting", "/min", "activity", 25),
        _single("temperature", "body_temperature", "Cel", "thermometer", 30),
        _single("weight", "body_weight", "kg", "user", 40),
        _single("spo2", "oxygen_saturation", "%", "activity", 50),
        _single("respiratory_rate", "respiratory_rate", "/min", "activity", 60),
        _single("height", "body_height", "cm", "user", 70),
        _single("bmi", "bmi", "kg/m2", "user", 80),
    )
}

#: every observation code owned by the module
VITAL_CODES: frozenset[str] = frozenset({BP_PANEL_CODE} | {c.code for t in VITAL_TYPES.values() for c in t.components})

#: aliases accepted by the generic ingest adapter and the API for ``type``
TYPE_ALIASES: dict[str, str] = {
    "bp": "bp",
    "blood_pressure": "bp",
    "bloodpressure": "bp",
    "blutdruck": "bp",
    "pulse": "pulse",
    "puls": "pulse",
    "heart_rate": "pulse",
    "heartrate": "pulse",
    "hr": "pulse",
    "resting_pulse": "resting_pulse",
    "resting_heart_rate": "resting_pulse",
    "heart_rate_resting": "resting_pulse",
    "ruhepuls": "resting_pulse",
    "temperature": "temperature",
    "temp": "temperature",
    "body_temperature": "temperature",
    "temperatur": "temperature",
    "weight": "weight",
    "body_weight": "weight",
    "body_mass": "weight",
    "gewicht": "weight",
    "spo2": "spo2",
    "oxygen_saturation": "spo2",
    "blood_oxygen_saturation": "spo2",
    "sauerstoffsaettigung": "spo2",
    "respiratory_rate": "respiratory_rate",
    "atemfrequenz": "respiratory_rate",
    "height": "height",
    "body_height": "height",
    "groesse": "height",
    "bmi": "bmi",
    "body_mass_index": "bmi",
}


def vital_type(slug_or_alias: str) -> VitalType | None:
    key = slug_or_alias.strip().lower().replace("-", "_").replace(" ", "_")
    key = key.replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    slug = TYPE_ALIASES.get(key, key)
    return VITAL_TYPES.get(slug)


def type_for_code(code: str | None, grouped: bool = False) -> VitalType | None:
    """Type of an observation code. Systolic/diastolic always belong to the BP panel."""
    if code in (SYSTOLIC, DIASTOLIC, BP_PANEL_CODE):
        return VITAL_TYPES["bp"]
    for vtype in VITAL_TYPES.values():
        if not vtype.is_panel and vtype.code == code:
            return vtype
    return None
