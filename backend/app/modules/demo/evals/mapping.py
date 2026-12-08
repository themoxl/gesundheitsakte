r"""Which payload key of a capture schema corresponds to which golden field.

Golden files use neutral field names (``name``, ``value``, ``unit``, ``documentDate`` ...). Capture payloads
are defined by the modules (``raw_name``, ``value_text`` ...). This module knows sensible aliases and reads
overrides from ``evals/mapping.yaml``::

    defaults:
      items: [items, results]            # where the list of entries lives (first match wins)
      fields:
        name: [raw_name, name]           # golden field -> candidate payload keys (dotted paths allowed)
    kinds:
      labs.lab_report:                   # capture kind (or module name) specific lists, tried first
        items: [results]
        fields: {value: [raw_value]}

Keys are compared normalised (case, ``_`` and ``-`` ignored): ``rawName`` == ``raw_name``.

Alias syntax (for payloads whose fields do not line up one to one with the neutral golden fields):

* ``reference.text`` - dotted path into objects; a number reaches into a list (``ingredients.0.name``)
* ``quantity+unit`` - join several values with a space (``20`` + ``Filmtabletten`` -> ``20 Filmtabletten``;
  whole numbers lose their ``.0``)
* ``icd10_code|^(\S+)`` - the first regex group of the value (``I10.90 G`` -> ``I10.90``); no match = absent
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from app.modules.demo.evals.normalize import is_empty, norm_key

DEFAULT_ITEM_LISTS = [
    "items",
    "results",
    "observations",
    "values",
    "entries",
    "rows",
    "diagnoses",
    "conditions",
    "immunizations",
    "vaccinations",
    "allergies",
    "medications",
    "measurements",
]

DEFAULT_FIELDS: dict[str, list[str]] = {
    "name": [
        "raw_name",
        "name",
        "label",
        "title",
        "display",
        "parameter",
        "analyte",
        "test",
        "text",
        "diagnosis",
        "ingredient",
        "active_ingredient",
        "substance",
        "product",
    ],
    "value": ["raw_value", "value", "value_text", "value_num", "result", "value_raw"],
    "unit": ["raw_unit", "unit", "unit_raw"],
    "reference": [
        "raw_reference",
        "reference",
        "reference_range",
        "ref_text",
        "range",
        "normal_range",
        "reference_text",
    ],
    "flag": ["lab_flag", "flag", "abnormal_flag", "interpretation"],
    "date": [
        "effective_at",
        "date",
        "collected_at",
        "sampled_at",
        "sample_date",
        "effective_date",
        "administered_at",
        "performed_at",
        "vaccinated_at",
    ],
    "documentDate": [
        "document_date",
        "collected_at",
        "sample_date",
        "sampled_at",
        "effective_at",
        "date",
        "collection_date",
    ],
    "reportDate": ["report_date", "reported_at", "issued_at", "befund_date", "result_date"],
    "labName": ["lab_name", "laboratory", "lab", "provider_name", "provider", "issuer"],
    "provider": ["provider_name", "provider", "issuer", "practice", "author", "facility", "institution"],
    "icd10": ["icd10gm", "icd10", "icd10_gm", "icd", "icd_code", "code"],
    "certainty": ["certainty", "status", "verification", "diagnosis_certainty", "qualifier", "verification_status"],
    "strength": ["strength", "dose_strength", "dosage_strength"],
    "form": ["form", "dosage_form", "dose_form"],
    "formCode": ["form_code", "dosage_form_code", "form"],
    "dosage": ["dosage", "scheme", "dose_pattern", "pattern", "dosage_text", "schedule"],
    "tradeName": ["trade_name", "brand_name", "product_name", "brand", "name"],
    "pzn": ["pzn"],
    "morning": ["morning", "dose_morning", "m"],
    "noon": ["noon", "midday", "dose_noon", "d"],
    "evening": ["evening", "dose_evening", "v"],
    "night": ["night", "bedtime", "dose_night", "h"],
    "dosageText": ["dosage_text", "free_text", "free_dosage", "t"],
    "hint": ["hint", "note", "notes", "instruction", "instructions", "i"],
    "reason": ["reason", "indication", "r"],
    "section": ["section", "section_title", "heading"],
    "asNeeded": ["as_needed", "prn", "on_demand"],
    "patientName": ["patient_name", "patient", "name"],
    "patientBirthDate": ["patient_birth_date", "birth_date", "date_of_birth", "dob"],
    "issuer": ["issuer", "author", "issued_by", "printed_by", "provider", "provider_name"],
    "issuedAt": ["issued_at", "printed_at", "created_at", "timestamp", "date"],
    "product": ["product", "vaccine", "trade_name", "name", "vaccine_name"],
    "batch": ["batch", "lot", "lot_number", "batch_number", "charge"],
    "targets": ["targets", "diseases", "target_diseases", "against", "protection_against"],
    "substance": ["substance", "allergen", "trigger", "agent", "name"],
    "reaction": ["reaction", "reactions", "symptoms", "manifestation"],
    "verification": ["verified_by", "verification", "evidence", "test", "diagnosed_by", "method"],
    "since": ["since", "onset", "date", "recorded_at", "diagnosed_at"],
    "issueDate": ["issue_date", "issued_at", "date", "document_date"],
    "procedureKind": ["kind", "procedure_kind", "modality", "type"],
    "title": ["title", "name", "procedure", "examination", "study"],
    "region": ["region", "body_site", "body_region", "site", "location"],
    "impression": ["impression", "summary", "conclusion", "assessment", "beurteilung", "result"],
    "expiry": ["expiry", "expiry_date", "expires_at", "exp", "best_before", "use_by"],
    "serial": ["serial", "serial_number", "sn"],
    "quantity": ["quantity", "package_size", "amount", "pack_size", "size"],
}

HEADER_CONTAINERS = ["header", "document", "meta", "metadata", "report", "patient", "source", "issuer"]


@dataclass
class KindMapping:
    items: list[str] = field(default_factory=lambda: list(DEFAULT_ITEM_LISTS))
    fields: dict[str, list[str]] = field(default_factory=lambda: {k: list(v) for k, v in DEFAULT_FIELDS.items()})

    def aliases(self, golden_field: str) -> list[str]:
        return self.fields.get(golden_field) or [golden_field]


@dataclass
class Mapping:
    defaults: KindMapping = field(default_factory=KindMapping)
    kinds: dict[str, KindMapping] = field(default_factory=dict)

    def for_kind(self, capture_kind: str | None, module: str | None = None) -> KindMapping:
        """Kind-specific lists first, then module-specific, then defaults."""
        merged = KindMapping(
            items=list(self.defaults.items), fields={k: list(v) for k, v in self.defaults.fields.items()}
        )
        for key in (module, capture_kind):
            specific = self.kinds.get(key or "")
            if specific is None:
                continue
            merged.items = _unique([*specific.items, *merged.items])
            for name, aliases in specific.fields.items():
                merged.fields[name] = _unique([*aliases, *merged.fields.get(name, [])])
        return merged


def _unique(values: list[str]) -> list[str]:
    seen: set[str] = set()
    return [v for v in values if not (v in seen or seen.add(v))]


def _kind_mapping(data: Any, base: KindMapping | None = None) -> KindMapping:
    if not isinstance(data, dict):
        return base or KindMapping(items=[], fields={})
    items = [str(i) for i in data.get("items") or []]
    fields = {str(k): [str(a) for a in (v or [])] for k, v in (data.get("fields") or {}).items()}
    if base is None:
        return KindMapping(items=items, fields=fields)
    merged = KindMapping(items=_unique([*items, *base.items]), fields={k: list(v) for k, v in base.fields.items()})
    for name, aliases in fields.items():
        merged.fields[name] = _unique([*aliases, *merged.fields.get(name, [])])
    return merged


def load_mapping(path: Path | None) -> Mapping:
    """Built-in aliases, extended by ``evals/mapping.yaml`` when it exists."""
    mapping = Mapping()
    if path is None or not path.is_file():
        return mapping
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    mapping.defaults = _kind_mapping(data.get("defaults"), mapping.defaults)
    mapping.kinds = {str(k): _kind_mapping(v) for k, v in (data.get("kinds") or {}).items()}
    return mapping


# --- payload access --------------------------------------------------------------------------------
def _normalized(obj: dict[str, Any]) -> dict[str, Any]:
    return {norm_key(str(k)): v for k, v in obj.items()}


def _plain_path(obj: Any, path: str) -> Any:
    current = obj
    for part in path.split("."):
        if isinstance(current, list) and part.isdigit():
            index = int(part)
            current = current[index] if index < len(current) else None
        elif isinstance(current, dict):
            current = _normalized(current).get(norm_key(part))
        else:
            return None
        if current is None:
            return None
    return current


def _joinable(value: Any) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def get_path(obj: Any, alias: str) -> Any:
    """Value at an alias (see the module docstring: dotted path, ``a+b`` join, ``path|regex``); ``None`` if
    absent. Keys are compared normalised."""
    path, _, pattern = alias.partition("|")
    if "+" in path:
        parts = [_plain_path(obj, p.strip()) for p in path.split("+")]
        joined = " ".join(_joinable(v) for v in parts if not is_empty(v))
        value: Any = joined or None
    else:
        value = _plain_path(obj, path)
    if pattern and value is not None:
        match = re.search(pattern, str(value))
        value = (match.group(1) if match.groups() else match.group(0)) if match else None
    return value


def alias_keys(alias: str) -> list[str]:
    """The payload property names an alias reads (for :func:`supported`)."""
    path = alias.partition("|")[0]
    return [p.strip().rsplit(".", 1)[-1] for p in path.split("+")]


def first_value(obj: dict[str, Any], aliases: list[str]) -> Any:
    for alias in aliases:
        value = get_path(obj, alias)
        if isinstance(value, dict):  # e.g. {"value": {"raw": "13,1"}} -> try common inner keys
            value = next((value[k] for k in ("raw", "text", "value", "name") if k in value), None)
        if not is_empty(value):
            return value
    return None


def _scalars(obj: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in obj.items() if not isinstance(v, list | dict)}


def _is_entry_list(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(v, dict) for v in value)


def iter_items(
    payload: Any, list_keys: list[str], inherited: dict[str, Any] | None = None, depth: int = 0
) -> Iterator[dict[str, Any]]:
    """Entries of the payload. Nested lists (e.g. ``reports[].results[]``) inherit their parents' scalars
    (a cumulative report's date column)."""
    if not isinstance(payload, dict) or depth > 3:
        return
    inherited = inherited or {}
    wanted = [norm_key(k) for k in list_keys]
    normalized = _normalized(payload)
    for key in wanted:
        value = normalized.get(key)
        if not isinstance(value, list) or not _is_entry_list(value):
            continue
        for entry in value:
            nested = next((k for k in wanted if _is_entry_list(_normalized(entry).get(k))), None)
            if nested is not None:
                yield from iter_items(entry, list_keys, {**inherited, **_scalars(entry)}, depth + 1)
            else:
                yield {**inherited, **entry}
        return
    for value in payload.values():  # look one level deeper (e.g. {"report": {"items": [...]}})
        if isinstance(value, dict):
            found = list(iter_items(value, list_keys, {**inherited, **_scalars(payload)}, depth + 1))
            if found:
                yield from found
                return


def header_value(payload: Any, aliases: list[str]) -> Any:
    if not isinstance(payload, dict):
        return None
    value = first_value(payload, aliases)
    if not is_empty(value):
        return value
    normalized = _normalized(payload)
    for container in HEADER_CONTAINERS:
        inner = normalized.get(container)
        if isinstance(inner, dict):
            value = first_value(inner, aliases)
            if not is_empty(value):
                return value
    return None


def schema_keys(json_schema: dict[str, Any] | None) -> set[str] | None:
    """All property names (normalised) of a JSON schema incl. ``$defs``; ``None`` = unknown schema."""
    if not json_schema:
        return None
    keys: set[str] = set()
    defs = {**(json_schema.get("$defs") or {}), **(json_schema.get("definitions") or {})}
    seen: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for child in node:
                walk(child)
            return
        if not isinstance(node, dict):
            return
        ref = node.get("$ref")
        if isinstance(ref, str) and ref not in seen:
            seen.add(ref)
            walk(defs.get(ref.rsplit("/", 1)[-1]))
        for name, child in (node.get("properties") or {}).items():
            keys.add(norm_key(name))
            walk(child)
        for key in ("items", "anyOf", "oneOf", "allOf", "additionalProperties"):
            if key in node:
                walk(node[key])

    walk(json_schema)
    return keys


def header_schema_keys(json_schema: dict[str, Any] | None) -> set[str] | None:
    """Property names that can hold a header field: top-level properties and the properties of top-level objects
    (``header``, ``document`` ...), but not those of list entries. ``None`` = unknown schema."""
    if not json_schema:
        return None
    defs = {**(json_schema.get("$defs") or {}), **(json_schema.get("definitions") or {})}

    def resolve(node: Any) -> Any:
        if isinstance(node, dict) and isinstance(node.get("$ref"), str):
            return defs.get(node["$ref"].rsplit("/", 1)[-1], {})
        if isinstance(node, dict):
            for branch in node.get("anyOf", []) + node.get("oneOf", []):
                if isinstance(branch, dict) and (branch.get("properties") or branch.get("$ref")):
                    return resolve(branch)
        return node

    keys: set[str] = set()
    for name, child in (resolve(json_schema).get("properties") or {}).items():
        keys.add(norm_key(name))
        inner = resolve(child)
        if isinstance(inner, dict) and inner.get("properties"):
            keys.update(norm_key(k) for k in inner["properties"])
    return keys


def supported(aliases: list[str], keys: set[str] | None) -> bool:
    """Whether a schema can express a field (any alias's last path segment is a schema property)."""
    if keys is None:
        return True
    return any(all(norm_key(key) in keys for key in alias_keys(alias)) for alias in aliases)
