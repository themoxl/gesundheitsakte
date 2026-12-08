"""Ingest adapters of the vitals module: ``POST /api/v1/ingest/<name>`` with a Bearer token (scope ``ingest``).

Adapters only translate foreign JSON into measurements; sending the same data twice is harmless (dedupe by
``source_ref`` per source and, across sources, by code + second + value). Bind the token to a person
(Einstellungen › API-Tokens) - most apps cannot add a ``person_id`` to their payload.

``health-auto-export`` - iOS app "Health Auto Export", REST automation, JSON format::

    {"data": {"metrics": [
        {"name": "blood_pressure", "units": "mmHg",
         "data": [{"date": "2026-01-01 08:00:00 +0100", "systolic": 120, "diastolic": 80}]},
        {"name": "heart_rate", "units": "count/min",
         "data": [{"date": "2026-01-01 08:00:00 +0100", "Min": 60, "Avg": 70, "Max": 80, "source": "Watch"}]},
        {"name": "weight_body_mass", "units": "kg", "data": [{"date": "...", "qty": 72.4}]}]}}

  Supported metrics: blood_pressure, heart_rate, resting_heart_rate, weight_body_mass, body_temperature,
  blood_oxygen_saturation, respiratory_rate, height, body_mass_index. Others are ignored (not rejected).

``health-connect`` - Android Health Connect via a companion app that posts webhooks. Expected shape
(record names as in the Health Connect API; units either as Health Connect objects or plain numbers)::

    {"person_id": "optional", "records": [
        {"type": "BloodPressure", "time": "2026-01-01T08:00:00+01:00",
         "systolic": {"inMillimetersOfMercury": 120}, "diastolic": {"inMillimetersOfMercury": 80},
         "measurementLocation": 3, "metadata": {"id": "uuid", "dataOrigin": "com.example.app"}},
        {"type": "HeartRate", "samples": [{"time": "...", "beatsPerMinute": 72}], "metadata": {"id": "..."}},
        {"type": "Weight", "time": "...", "weight": {"inKilograms": 72.4}},
        {"type": "BodyTemperature", "time": "...", "temperature": {"inCelsius": 37.2}, "measurementLocation": 8},
        {"type": "OxygenSaturation", "time": "...", "percentage": {"value": 97}},
        {"type": "RespiratoryRate", "time": "...", "rate": 16},
        {"type": "Height", "time": "...", "height": {"inMeters": 1.8}},
        {"type": "RestingHeartRate", "time": "...", "beatsPerMinute": 58}]}

  A keyed form is accepted as well: ``{"blood_pressure": [{"time", "systolic", "diastolic"}],
  "heart_rate": [{"time", "bpm"}], "weight": [{"time", "kilograms"}], ...}``.

``generic`` - simplest format for own scripts: a list (token bound to a person) or ``{"person_id", "measurements"}``::

    [{"type": "bp", "time": "2026-01-01T08:00:00+01:00", "systolic": 120, "diastolic": 80, "pulse": 64,
      "id": "optional-external-id", "device": "optional", "note": "optional"},
     {"type": "weight", "time": "...", "value": 72.4, "unit": "kg"}]

``home-assistant`` - ``rest_command`` payload of one sensor state (or ``{"states": [...]}``)::

    {"entity_id": "sensor.bp_systolic", "state": "121", "unit": "mmHg", "last_changed": "...",
     "attributes": {"unit_of_measurement": "mmHg", "measured_at": "..."}}

  The observation code comes from the entity mapping (Einstellungen › Integrationen) or an explicit
  ``"code"`` in the payload. Sensors with the same mapping ``group_key`` and time form one BP panel.
  Dedupe uses the measurement time (``attributes.measured_at`` / ``timestamp``, else ``last_changed``).

Withings / Garmin: not implemented (see the module report: OAuth app registration, public callback and
refresh-token storage would be needed; their CSV exports can be imported with the table import).
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth.models import ApiToken
from app.core.ingest.contract import IngestResult, resolve_ingest_person
from app.core.persons.models import Person
from app.errors import ApiError
from app.modules.vitals.models import VitalsHaMapping
from app.modules.vitals.service import record_component, record_measurement, to_seconds
from app.modules.vitals.timeparse import parse_timestamp
from app.modules.vitals.types import (
    DIASTOLIC,
    HEART_RATE,
    SYSTOLIC,
    VITAL_CODES,
    VITAL_TYPES,
    VitalType,
    type_for_code,
    vital_type,
)

MAX_ITEMS = 50_000
MAX_ERRORS = 50


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        text = value.strip().replace(",", ".")
        try:
            return float(text)
        except ValueError:
            return None
    return None


class Writer:
    """Collects an :class:`IngestResult` while writing measurements for one person."""

    def __init__(self, session: Session, token: ApiToken, person: Person, adapter: str) -> None:
        self.session = session
        self.person = person
        self.adapter = adapter
        self.source = f"integration:{token.name}"[:64]
        self.result = IngestResult()
        self.ignored: set[str] = set()

    def error(self, message: str) -> None:
        if len(self.result.errors) < MAX_ERRORS:
            self.result.errors.append(message)

    def reject(self, index: Any, reason: str) -> None:
        self.result.rejected += 1
        self.error(f"item {index}: {reason}")

    def ignore(self, name: str) -> None:
        if name not in self.ignored:
            self.ignored.add(name)
            self.error(f"ignored: {name[:60]}")

    def add(
        self,
        index: Any,
        vtype: VitalType,
        at: datetime | None,
        values: dict[str, float | None],
        *,
        units: dict[str, str | None] | None = None,
        ref: str | None = None,
        device: str | None = None,
        note: str | None = None,
        context: dict[str, Any] | None = None,
    ) -> None:
        if at is None:
            self.reject(index, "missing or invalid time")
            return
        outcome = record_measurement(
            self.session,
            person_id=self.person.id,
            vtype=vtype,
            at=at,
            values=values,
            units=units,
            source=self.source,
            source_ref=ref[:200] if ref else None,
            device=device[:120] if device else None,
            note=note[:2000] if note else None,
            context={"adapter": self.adapter, **(context or {})},
        )
        if outcome.status == "created":
            self.result.accepted += 1
            self.result.created_ids.extend(o.id for o in outcome.created)
        elif outcome.status == "duplicate":
            self.result.duplicates += 1
        else:
            self.reject(index, ", ".join(outcome.errors) or "rejected")


def _person(session: Session, token: ApiToken, payload: Any) -> Person:
    requested = payload.get("person_id") or payload.get("personId") if isinstance(payload, dict) else None
    return resolve_ingest_person(session, token, requested if isinstance(requested, str) else None)


def _items(value: Any) -> list[Any]:
    if not isinstance(value, list):
        return []
    if len(value) > MAX_ITEMS:
        raise ApiError(413, "too_many_items", f"At most {MAX_ITEMS} items per request")
    return value


# --- Health Auto Export (iOS) ---------------------------------------------------------------------
HAE_METRICS: dict[str, str] = {
    "blood_pressure": "bp",
    "heart_rate": "pulse",
    "resting_heart_rate": "resting_pulse",
    "weight_body_mass": "weight",
    "body_mass": "weight",
    "weight": "weight",
    "body_temperature": "temperature",
    "blood_oxygen_saturation": "spo2",
    "oxygen_saturation": "spo2",
    "respiratory_rate": "respiratory_rate",
    "height": "height",
    "body_mass_index": "bmi",
}
HAE_UNITS: dict[str, str | None] = {"count/min": "/min", "degc": "Cel", "degf": "[degF]", "count": None, "bpm": "/min"}


def _hae_unit(raw: Any, vtype: VitalType) -> str | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    key = raw.strip().lower()
    if key in HAE_UNITS:
        return HAE_UNITS[key]
    return raw.strip()


class HealthAutoExportAdapter:
    name = "health-auto-export"
    description = "Health Auto Export (iOS) REST automation, JSON format"

    def ingest(self, payload: Any, token: ApiToken, session: Session) -> IngestResult:
        if not isinstance(payload, dict):
            return IngestResult(rejected=1, errors=["invalid payload (object expected)"])
        data = payload.get("data", payload)
        metrics = _items(data.get("metrics") if isinstance(data, dict) else None)
        writer = Writer(session, token, _person(session, token, payload), self.name)
        for m_index, metric in enumerate(metrics):
            if not isinstance(metric, dict):
                writer.reject(m_index, "invalid metric")
                continue
            name = str(metric.get("name", "")).strip().lower()
            slug = HAE_METRICS.get(name)
            if slug is None:
                writer.ignore(f"metric {name}")
                continue
            vtype = VITAL_TYPES[slug]
            unit = _hae_unit(metric.get("units"), vtype)
            for d_index, item in enumerate(_items(metric.get("data"))):
                index = f"{name}[{d_index}]"
                if not isinstance(item, dict):
                    writer.reject(index, "invalid entry")
                    continue
                stamp = item.get("date")
                at = parse_timestamp(stamp)
                device = item.get("source") if isinstance(item.get("source"), str) else None
                ref = f"hae:{name}:{stamp}:{device or ''}"
                if vtype.is_panel:
                    values = {"systolic": _number(item.get("systolic")), "diastolic": _number(item.get("diastolic"))}
                    pulse = _number(item.get("heart_rate") or item.get("pulse"))
                    if pulse is not None:
                        values["pulse"] = pulse
                    writer.add(index, vtype, at, values, ref=ref, device=device)
                    continue
                value = _number(item.get("qty"))
                context: dict[str, Any] = {}
                if value is None and item.get("Avg") is not None:
                    value = _number(item.get("Avg"))
                    context = {"aggregate": "avg", "min": _number(item.get("Min")), "max": _number(item.get("Max"))}
                if value is None:
                    value = _number(item.get("value"))
                if value is None:
                    writer.reject(index, "missing value")
                    continue
                if slug == "spo2" and value <= 1.0:
                    value *= 100  # fraction -> percent
                writer.add(
                    index, vtype, at, {"value": value}, units={"value": unit}, ref=ref, device=device, context=context
                )
        return writer.result


# --- Health Connect (Android companion webhook) ----------------------------------------------------
HC_TYPES: dict[str, str] = {
    "bloodpressure": "bp",
    "heartrate": "pulse",
    "restingheartrate": "resting_pulse",
    "weight": "weight",
    "bodytemperature": "temperature",
    "oxygensaturation": "spo2",
    "spo2": "spo2",
    "respiratoryrate": "respiratory_rate",
    "height": "height",
}
HC_TEMPERATURE_SITES = {
    1: "armpit",
    2: "finger",
    3: "forehead",
    4: "mouth",
    5: "rectum",
    6: "temporal_artery",
    7: "toe",
    8: "ear",
    9: "wrist",
    10: "vagina",
}
HC_BP_LOCATIONS = {1: "left_wrist", 2: "right_wrist", 3: "left_upper_arm", 4: "right_upper_arm"}


def _hc_key(name: Any) -> str:
    key = str(name or "").lower().replace("_", "").replace("-", "").replace(" ", "")
    return key[: -len("record")] if key.endswith("record") else key


def _quantity(value: Any, conversions: Mapping[str, tuple[str | None, float]]) -> tuple[float | None, str | None]:
    """Health Connect unit objects (``{"inKilograms": 72}``) or plain numbers -> ``(value, unit)``."""
    plain = _number(value)
    if plain is not None:
        return plain, None
    if isinstance(value, dict):
        for key, (unit, factor) in conversions.items():
            if key in value:
                number = _number(value[key])
                return (number * factor if number is not None else None), unit
    return None, None


PRESSURE = {"inMillimetersOfMercury": ("mm[Hg]", 1.0), "millimetersOfMercury": ("mm[Hg]", 1.0), "value": (None, 1.0)}
MASS = {
    "inKilograms": ("kg", 1.0),
    "kilograms": ("kg", 1.0),
    "inGrams": ("kg", 0.001),
    "inPounds": ("[lb_av]", 1.0),
    "value": (None, 1.0),
}
TEMPERATURE = {
    "inCelsius": ("Cel", 1.0),
    "celsius": ("Cel", 1.0),
    "inFahrenheit": ("[degF]", 1.0),
    "value": (None, 1.0),
}
PERCENT = {"value": ("%", 1.0), "percentage": ("%", 1.0)}
LENGTH = {
    "inMeters": ("cm", 100.0),
    "meters": ("cm", 100.0),
    "inCentimeters": ("cm", 1.0),
    "inInches": ("[in_i]", 1.0),
    "value": (None, 1.0),
}


def _first(record: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if record.get(key) is not None:
            return record[key]
    return None


class HealthConnectAdapter:
    name = "health-connect"
    description = "Android Health Connect via companion app webhook (records JSON)"

    def ingest(self, payload: Any, token: ApiToken, session: Session) -> IngestResult:
        if not isinstance(payload, dict):
            return IngestResult(rejected=1, errors=["invalid payload (object expected)"])
        writer = Writer(session, token, _person(session, token, payload), self.name)
        records: list[tuple[str, dict[str, Any]]] = []
        for record in _items(payload.get("records")):
            if isinstance(record, dict):
                records.append((_hc_key(record.get("type") or record.get("recordType")), record))
            else:
                writer.reject(len(records), "invalid record")
        for key, value in payload.items():
            if key in ("records", "person_id", "personId") or not isinstance(value, list):
                continue
            for record in _items(value):
                if isinstance(record, dict):
                    records.append((_hc_key(key), record))
        for index, (kind, record) in enumerate(records):
            self._record(writer, index, kind, record)
        return writer.result

    def _record(self, writer: Writer, index: int, kind: str, record: dict[str, Any]) -> None:
        slug = HC_TYPES.get(kind)
        if slug is None:
            writer.ignore(f"record {kind}")
            return
        vtype = VITAL_TYPES[slug]
        metadata = record.get("metadata") if isinstance(record.get("metadata"), dict) else {}
        device = metadata.get("dataOrigin") or (metadata.get("device") or {}).get("model") if metadata else None
        device = device if isinstance(device, str) else None
        record_id = metadata.get("id") if metadata else None
        stamp = _first(record, "time", "startTime", "timestamp", "date")
        at = parse_timestamp(stamp)
        ref = f"hc:{record_id or kind}:{stamp}"
        if slug == "pulse" and isinstance(record.get("samples"), list):
            for s_index, sample in enumerate(record["samples"]):
                if not isinstance(sample, dict):
                    writer.reject(f"{index}.{s_index}", "invalid sample")
                    continue
                s_stamp = _first(sample, "time", "timestamp")
                bpm = _number(_first(sample, "beatsPerMinute", "bpm", "value"))
                writer.add(
                    f"{index}.{s_index}",
                    vtype,
                    parse_timestamp(s_stamp),
                    {"value": bpm},
                    ref=f"hc:{record_id or kind}:{s_stamp}",
                    device=device,
                )
            return
        if slug == "bp":
            systolic, unit_s = _quantity(record.get("systolic"), PRESSURE)
            diastolic, unit_d = _quantity(record.get("diastolic"), PRESSURE)
            values: dict[str, float | None] = {"systolic": systolic, "diastolic": diastolic}
            pulse = _number(_first(record, "pulse", "heartRate", "bpm"))
            if pulse is not None:
                values["pulse"] = pulse
            location = record.get("measurementLocation")
            context = {"location": HC_BP_LOCATIONS[location]} if location in HC_BP_LOCATIONS else {}
            writer.add(
                index,
                vtype,
                at,
                values,
                units={"systolic": unit_s, "diastolic": unit_d},
                ref=ref,
                device=device,
                context=context,
            )
            return
        context: dict[str, Any] = {}
        unit: str | None = None
        if slug in ("pulse", "resting_pulse"):
            value = _number(_first(record, "beatsPerMinute", "bpm", "value"))
        elif slug == "weight":
            value, unit = _quantity(_first(record, "weight", "kilograms", "mass", "value"), MASS)
        elif slug == "temperature":
            value, unit = _quantity(_first(record, "temperature", "celsius", "value"), TEMPERATURE)
            site = record.get("measurementLocation")
            if site in HC_TEMPERATURE_SITES:
                context["site"] = HC_TEMPERATURE_SITES[site]
        elif slug == "spo2":
            value, unit = _quantity(_first(record, "percentage", "value"), PERCENT)
            if value is not None and value <= 1.0:
                value *= 100
        elif slug == "respiratory_rate":
            value = _number(_first(record, "rate", "value"))
        else:  # height
            value, unit = _quantity(_first(record, "height", "meters", "value"), LENGTH)
            if value is not None and unit is None:
                value, unit = (value * 100, "cm") if value < 3 else (value, "cm")
        writer.add(index, vtype, at, {"value": value}, units={"value": unit}, ref=ref, device=device, context=context)


# --- generic JSON list -----------------------------------------------------------------------------
class GenericVitalsAdapter:
    name = "generic"
    description = "Simple JSON list of vital measurements (type, time, value or systolic/diastolic/pulse)"

    def ingest(self, payload: Any, token: ApiToken, session: Session) -> IngestResult:
        if isinstance(payload, list):
            items, person = _items(payload), resolve_ingest_person(session, token, None)
        elif isinstance(payload, dict):
            items, person = _items(payload.get("measurements")), _person(session, token, payload)
        else:
            return IngestResult(rejected=1, errors=["invalid payload (list or object expected)"])
        writer = Writer(session, token, person, self.name)
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                writer.reject(index, "invalid item")
                continue
            vtype = vital_type(str(item.get("type", ""))) or type_for_code(str(item.get("code", "")))
            if vtype is None:
                writer.reject(index, "unknown type")
                continue
            at = parse_timestamp(_first(item, "time", "at", "date", "timestamp", "effective_at"))
            external = item.get("id")
            ref = f"generic:{external}" if isinstance(external, str | int) and str(external) else None
            note = item.get("note") if isinstance(item.get("note"), str) else None
            device = item.get("device") if isinstance(item.get("device"), str) else None
            if vtype.is_panel:
                values = {key: _number(item.get(key)) for key in ("systolic", "diastolic", "pulse")}
                unit = item.get("unit") if isinstance(item.get("unit"), str) else None
                units = {"systolic": unit, "diastolic": unit} if unit else None
                writer.add(index, vtype, at, values, units=units, ref=ref, device=device, note=note)
            else:
                unit = item.get("unit") if isinstance(item.get("unit"), str) else None
                writer.add(
                    index,
                    vtype,
                    at,
                    {"value": _number(item.get("value"))},
                    units={"value": unit},
                    ref=ref,
                    device=device,
                    note=note,
                )
        return writer.result


# --- Home Assistant (rest_command push) ------------------------------------------------------------
HA_TIME_ATTRIBUTES = ("measured_at", "measurement_time", "timestamp", "last_measurement", "last_measured", "time")
HA_UNAVAILABLE = {"", "unknown", "unavailable", "none", "null"}


def _ha_states(payload: Any) -> list[Any]:
    if isinstance(payload, list):
        return _items(payload)
    if isinstance(payload, dict) and isinstance(payload.get("states"), list):
        return _items(payload["states"])
    return [payload]


def _ha_group_id(group_key: str, at: datetime) -> str:
    minute = to_seconds(at).replace(second=0).isoformat()
    return hashlib.sha256(f"ha|{group_key}|{minute}".encode()).hexdigest()[:32]


def _code_for(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    if value in VITAL_CODES:
        return value
    vtype = vital_type(value)
    return vtype.code if vtype is not None and not vtype.is_panel else None


class HomeAssistantAdapter:
    name = "home-assistant"
    description = "Home Assistant rest_command push (entity_id, state, unit, attributes, last_changed)"

    def ingest(self, payload: Any, token: ApiToken, session: Session) -> IngestResult:
        states = _ha_states(payload)
        default_person = payload.get("person_id") if isinstance(payload, dict) else None
        mappings = self._mappings(session, [s.get("entity_id") for s in states if isinstance(s, dict)])
        result = IngestResult()
        source = f"integration:{token.name}"[:64]
        for index, state in enumerate(states):
            if not isinstance(state, dict):
                result.rejected += 1
                self._error(result, f"item {index}: invalid state")
                continue
            entity_id = str(state.get("entity_id") or "").strip()
            mapping = mappings.get(entity_id)
            raw_attributes = state.get("attributes")
            attributes: dict[str, Any] = raw_attributes if isinstance(raw_attributes, dict) else {}
            stamp = next((attributes[k] for k in HA_TIME_ATTRIBUTES if attributes.get(k)), None)
            stamp = stamp or state.get("measured_at") or state.get("last_changed") or state.get("last_updated")
            at = parse_timestamp(stamp)
            if at is None:
                result.rejected += 1
                self._error(result, f"item {index}: missing or invalid time")
                continue
            group_key = (mapping.group_key if mapping else None) or state.get("group_key")
            # several values in one call: {"values": {"bp_systolic": 120, "bp_diastolic": 80, "heart_rate": 64}}
            values = state.get("values") if isinstance(state.get("values"), dict) else None
            if values:
                group_key = group_key or entity_id or "values"
                entries = [(_code_for(k), v, None) for k, v in values.items()]
            else:
                code = (mapping.code if mapping and mapping.enabled else None) or _code_for(state.get("code"))
                if mapping is not None and not mapping.enabled:
                    code = None
                unit = (mapping.unit if mapping and mapping.unit else None) or state.get("unit")
                unit = unit or attributes.get("unit_of_measurement")
                entries = [(code, state.get("state"), unit if isinstance(unit, str) else None)]
            if all(code is None for code, _raw, _unit in entries):
                result.rejected += len(entries)
                self._error(result, f"item {index}: entity not mapped")
                continue
            requested = state.get("person_id") or default_person
            person_id = mapping.person_id if mapping is not None and mapping.person_id else None
            person = resolve_ingest_person(
                session, token, person_id or (requested if isinstance(requested, str) else None)
            )
            for code, raw, unit in entries:
                if code is None:
                    result.rejected += 1
                    self._error(result, f"item {index}: entity not mapped")
                    continue
                if isinstance(raw, str) and raw.strip().lower() in HA_UNAVAILABLE:
                    result.rejected += 1
                    self._error(result, f"item {index}: state unavailable")
                    continue
                value = _number(raw)
                if value is None:
                    result.rejected += 1
                    self._error(result, f"item {index}: state is not a number")
                    continue
                grouped = code in (SYSTOLIC, DIASTOLIC) or (code == HEART_RATE and group_key)
                group_id = _ha_group_id(str(group_key or entity_id), at) if grouped else None
                observation, status, error = record_component(
                    session,
                    person_id=person.id,
                    code_id=code,
                    value=value,
                    unit=unit,
                    at=at,
                    source=source,
                    source_ref=f"ha:{entity_id}:{code}:{to_seconds(at).isoformat()}"[:200],
                    group_id=group_id,
                    device=str(attributes.get("friendly_name") or entity_id)[:120] or None,
                    context={"adapter": self.name, "entity_id": entity_id[:255]},
                )
                if status == "created" and observation is not None:
                    result.accepted += 1
                    result.created_ids.append(observation.id)
                elif status == "duplicate":
                    result.duplicates += 1
                else:
                    result.rejected += 1
                    self._error(result, f"item {index}: {error}")
        return result

    @staticmethod
    def _error(result: IngestResult, message: str) -> None:
        if len(result.errors) < MAX_ERRORS:
            result.errors.append(message)

    @staticmethod
    def _mappings(session: Session, entity_ids: Iterable[Any]) -> dict[str, VitalsHaMapping]:
        ids = [str(e) for e in entity_ids if e]
        if not ids:
            return {}
        rows = session.scalars(select(VitalsHaMapping).where(VitalsHaMapping.entity_id.in_(ids)))
        return {row.entity_id: row for row in rows}


ADAPTERS = [HealthAutoExportAdapter(), HealthConnectAdapter(), GenericVitalsAdapter(), HomeAssistantAdapter()]
