"""Apple Health ECG export (``electrocardiograms/ecg_*.csv``), German and English.

Layout: ``key,value`` metadata lines (Name, Geburtsdatum/Date of Birth, Aufzeichnungsdatum/Recorded Date,
Klassifizierung/Classification, Symptome/Symptoms, Software-Version, Gerät/Device, Abtastrate/Sample Rate
"512 Hertz", optionally Ableitung/Lead and Einheit/Unit), an empty line, then one voltage per line (µV).

Kept: recording time, the device's classification and symptoms **verbatim** (the device's statement, shown as
"Geräteklassifizierung laut Export"), software version, device, sample rate, lead and unit. **Not kept:** the
name and the date of birth from the export header - the record already belongs to a person.
"""

from __future__ import annotations

import csv
import io
import math
import re
from dataclasses import dataclass, field
from datetime import datetime

from app.errors import bad_request

MAX_BYTES = 8 * 1024 * 1024
MAX_SAMPLES = 2_000_000
KEYS = {
    "name": "name",
    "geburtsdatum": "birth_date",
    "date of birth": "birth_date",
    "aufzeichnungsdatum": "recorded_at",
    "recorded date": "recorded_at",
    "klassifizierung": "classification",
    "classification": "classification",
    "symptome": "symptoms",
    "symptoms": "symptoms",
    "software-version": "software_version",
    "software version": "software_version",
    "gerät": "device",
    "device": "device",
    "abtastrate": "sample_rate",
    "sample rate": "sample_rate",
    "ableitung": "lead",
    "lead": "lead",
    "einheit": "unit",
    "unit": "unit",
}
DROPPED = frozenset({"name", "birth_date"})
UNITS = {"µv": 0.001, "μv": 0.001, "uv": 0.001, "mikrovolt": 0.001, "microvolts": 0.001, "mv": 1.0}


@dataclass
class SmartwatchEcg:
    fs: float
    values_mv: list[float]
    meta: dict[str, str] = field(default_factory=dict)  # verbatim header values (without name/birth date)
    recorded_at: datetime | None = None
    lead: str = "I"
    raw_unit: str = "µV"


def _number(text: str) -> float:
    value = text.strip().strip('"').strip()
    if "," in value and "." not in value:
        value = value.replace(",", ".")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError
    return number


def _sample_rate(text: str) -> float:
    match = re.search(r"(\d+(?:[.,]\d+)?)\s*(hertz|hz)\b", text, re.IGNORECASE)
    if not match:
        raise ValueError
    rate = float(match.group(1).replace(",", "."))
    if not 50 <= rate <= 10_000:
        raise ValueError
    return rate


def _recorded_at(text: str) -> datetime | None:
    for fmt in ("%Y-%m-%d %H:%M:%S %z", "%Y-%m-%d %H:%M:%S", "%d.%m.%Y %H:%M:%S %z", "%d.%m.%Y %H:%M"):
        try:
            return datetime.strptime(text.strip(), fmt)
        except ValueError:
            continue
    return None


def _lead_name(text: str) -> str:
    match = re.search(r"\b(I{1,3}|aVR|aVL|aVF|V[1-6])\b", text)
    return match.group(1) if match else "I"


def looks_like_apple(text: str) -> bool:
    head = text.removeprefix("\ufeff")[:2000].casefold()
    return ("abtastrate" in head or "sample rate" in head) and ("hertz" in head or "hz" in head)


def parse_apple_csv(text: str) -> SmartwatchEcg:
    """Parse an Apple Health ECG CSV; 400 ``invalid_smartwatch_csv`` if the layout does not match."""
    try:
        meta: dict[str, str] = {}
        values: list[float] = []
        reader = csv.reader(io.StringIO(text.removeprefix("\ufeff")))
        in_data = False
        for row in reader:
            cells = [c.strip() for c in row]
            if not any(cells):
                continue
            if not in_data:
                key = KEYS.get(cells[0].casefold())
                if key is not None:
                    if key not in DROPPED:
                        meta[key] = ",".join(cells[1:]).strip()[:300]
                    continue
                if len(cells) == 1 or (len(cells) == 2 and re.fullmatch(r"-?\d+", cells[1] or "")):
                    in_data = True
                else:
                    continue  # unknown header line (newer exports): ignore
            # data: one value per line; a German export may split "12,345" into two CSV cells
            joined = ",".join(c for c in cells if c != "")
            values.append(_number(joined))
            if len(values) > MAX_SAMPLES:
                raise ValueError
        if "sample_rate" not in meta or len(values) < 2:
            raise ValueError
        fs = _sample_rate(meta["sample_rate"])
        unit_text = meta.get("unit", "µV")
        factor = UNITS.get(unit_text.casefold().replace(" ", ""))
        if factor is None:
            raise ValueError
        return SmartwatchEcg(
            fs=fs,
            values_mv=[round(v * factor, 6) for v in values],
            meta=meta,
            recorded_at=_recorded_at(meta.get("recorded_at", "")),
            lead=_lead_name(meta.get("lead", "")),
            raw_unit=unit_text or "µV",
        )
    except (ValueError, csv.Error, OverflowError) as exc:
        raise bad_request(
            "invalid_smartwatch_csv", "Expected an Apple Health ECG export (header with sample rate, values in µV)"
        ) from exc
