"""Observation services for labs, vitals, ingest adapters and capture schemas.

==========================================================  ==============================================
``resolve_code(session, raw_name, category=None)``           alias lookup -> code id or ``None``
``resolve_codes(session, raw_name, category=None)``          all alias matches (a printed name may fit several)
``normalize_unit(session, raw_unit)``                        unit alias -> UCUM (unknown: returned trimmed)
``canonical_value(session, code, value, unit)``              ``(value_canonical, unit_canonical)``
``add_user_alias(session, code_id, alias, lang)``            learn from review corrections (plan.md §7)
``find_duplicate(session, ...)``                             dedupe rule from plan.md §9
``upsert_observation(session, data) -> (obs, created)``      idempotent insert (ingest, imports)
==========================================================  ==============================================
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, NamedTuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.observations.models import CodeAlias, Observation, ObservationCode, UnitAlias
from app.core.observations.units import convert
from app.text import normalize_key


class AliasMatch(NamedTuple):
    code_id: str
    source: str  # "user" (learned from a correction) | "catalog"


def resolve_codes(session: Session, raw_name: str, category: str | None = None) -> list[AliasMatch]:
    """Every code with an alias matching ``raw_name``: learned (``user``) aliases first, then catalog order.

    One printed name can belong to several codes (``Alpha-1-Globulin`` in % and in g/dL); callers that know the
    printed unit pick among them (labs: ``resolve_lab_value``)."""
    key = normalize_key(raw_name)
    if not key:
        return []
    query = select(CodeAlias.code_id, CodeAlias.source).join(ObservationCode, ObservationCode.id == CodeAlias.code_id)
    query = query.where(CodeAlias.alias == key)
    if category:
        query = query.where(ObservationCode.category == category)
    query = query.order_by(CodeAlias.source.desc(), ObservationCode.sort_order, ObservationCode.id)  # "user" first
    matches: dict[str, str] = {}
    for code_id, source in session.execute(query):
        matches.setdefault(code_id, source)
    return [AliasMatch(code_id, source) for code_id, source in matches.items()]


def resolve_code(session: Session, raw_name: str, category: str | None = None) -> str | None:
    matches = resolve_codes(session, raw_name, category)
    return matches[0].code_id if matches else None


def normalize_unit(session: Session, raw_unit: str | None) -> str | None:
    if raw_unit is None:
        return None
    raw = raw_unit.strip()
    if not raw:
        return None
    exact = session.scalar(select(UnitAlias.ucum).where(UnitAlias.raw == raw, UnitAlias.exact.is_(True)))
    if exact:
        return exact
    ucum = session.scalar(select(UnitAlias.ucum).where(UnitAlias.raw == normalize_key(raw), UnitAlias.exact.is_(False)))
    return ucum or raw


def canonical_value(
    session: Session, code_id: str | None, value: float | None, unit: str | None
) -> tuple[float | None, str | None]:
    if code_id is None or value is None or unit is None:
        return None, None
    code = session.get(ObservationCode, code_id)
    if code is None or not code.canonical_unit:
        return None, None
    converted = convert(value, unit, code.canonical_unit, code.molar_mass)
    return (converted, code.canonical_unit) if converted is not None else (None, None)


def add_user_alias(session: Session, code_id: str, alias: str, lang: str | None = None) -> CodeAlias:
    key = normalize_key(alias)
    existing = session.scalar(select(CodeAlias).where(CodeAlias.code_id == code_id, CodeAlias.alias == key))
    if existing is not None:
        return existing
    row = CodeAlias(code_id=code_id, alias=key, display=alias.strip(), lang=lang, source="user")
    session.add(row)
    session.flush()
    return row


def find_duplicate(
    session: Session,
    *,
    person_id: str,
    source: str,
    code: str | None,
    effective_at: datetime,
    value_num: float | None = None,
    value_text: str | None = None,
    source_ref: str | None = None,
    raw_name: str | None = None,
) -> Observation | None:
    """plan.md §9: same ``source_ref`` (per person+source), else same source + code + time + value.

    Without a code the analyte is only known by its printed name: unmapped values are merged only when
    ``raw_name`` matches too (two different allergens with the same result on one day stay two values)."""
    if source_ref:
        found = session.scalar(
            select(Observation).where(
                Observation.person_id == person_id, Observation.source == source, Observation.source_ref == source_ref
            )
        )
        if found is not None:
            return found
    if code is None and not raw_name:
        return None
    query = select(Observation).where(
        Observation.person_id == person_id,
        Observation.source == source,
        Observation.code == code if code is not None else Observation.code.is_(None),
        Observation.effective_at == effective_at,
    )
    if code is None:
        query = query.where(Observation.raw_name == raw_name)
    query = query.where(Observation.value_num == value_num) if value_num is not None else query
    query = query.where(Observation.value_text == value_text) if value_text is not None else query
    return session.scalar(query.limit(1))


def upsert_observation(session: Session, data: dict[str, Any]) -> tuple[Observation, bool]:
    """Insert an observation unless a duplicate exists. ``data`` = Observation column values (must contain
    person_id, category, effective_at, source). Units are normalised and canonical values computed.
    Returns ``(observation, created)``. Caller commits."""
    data = dict(data)
    data["unit"] = normalize_unit(session, data.get("unit"))
    duplicate = find_duplicate(
        session,
        person_id=data["person_id"],
        source=data["source"],
        code=data.get("code"),
        effective_at=data["effective_at"],
        value_num=data.get("value_num"),
        value_text=data.get("value_text"),
        source_ref=data.get("source_ref"),
        raw_name=data.get("raw_name"),
    )
    if duplicate is not None:
        return duplicate, False
    if data.get("code") and "loinc" not in data:
        code = session.get(ObservationCode, data["code"])
        data["loinc"] = code.loinc if code else None
    if data.get("value_canonical") is None:
        data["value_canonical"], data["unit_canonical"] = canonical_value(
            session, data.get("code"), data.get("value_num"), data.get("unit")
        )
    observation = Observation(**data)
    session.add(observation)
    session.flush()
    return observation, True
