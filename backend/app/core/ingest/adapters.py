"""Built-in generic adapter ``observations`` - the reference for module adapters.

Payload::

    {"person_id": "...",            # omit when the token is bound to a person
     "observations": [
        {"code": "bp_systolic", "value": 128, "unit": "mm[Hg]", "effective_at": "2026-12-03T07:30:00Z",
         "source_ref": "ha-123", "device": "Omron M500"}]}
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from app.core.auth.models import ApiToken
from app.core.ingest.contract import IngestResult, resolve_ingest_person
from app.core.observations.models import ObservationCode
from app.core.observations.service import upsert_observation
from app.db import utcnow


class GenericObservation(BaseModel):
    code: str
    value: float | None = None
    value_text: str | None = None
    unit: str | None = None
    effective_at: datetime
    source_ref: str | None = Field(default=None, max_length=200)
    device: str | None = None
    group_id: str | None = None
    context: dict[str, Any] | None = None


class GenericPayload(BaseModel):
    person_id: str | None = None
    observations: list[GenericObservation] = Field(default_factory=list, max_length=10000)


class GenericObservationAdapter:
    name = "observations"
    description = "Generic JSON list of observations (catalog codes)"

    def ingest(self, payload: Any, token: ApiToken, session: Session) -> IngestResult:
        try:
            data = GenericPayload.model_validate(payload)
        except ValidationError as exc:
            return IngestResult(rejected=1, errors=[f"invalid payload ({len(exc.errors())} errors)"])
        person = resolve_ingest_person(session, token, data.person_id)
        result = IngestResult()
        source = f"integration:{token.name}"
        for index, item in enumerate(data.observations):
            code = session.get(ObservationCode, item.code)
            if code is None or (item.value is None and not item.value_text):
                result.rejected += 1
                result.errors.append(f"item {index}: unknown code or missing value")
                continue
            observation, created = upsert_observation(
                session,
                {
                    "person_id": person.id,
                    "category": code.category,
                    "code": code.id,
                    "value_num": item.value,
                    "value_text": item.value_text,
                    "unit": item.unit or code.canonical_unit,
                    "effective_at": item.effective_at,
                    "source": source,
                    "source_ref": item.source_ref,
                    "device": item.device,
                    "group_id": item.group_id,
                    "context_json": item.context,
                    "verified_at": utcnow(),  # device data counts as confirmed (plan.md §6)
                },
            )
            if created:
                result.accepted += 1
                result.created_ids.append(observation.id)
            else:
                result.duplicates += 1
        return result
