"""Allergies (Allergien und Unverträglichkeiten): substance, reaction, severity and verification as recorded."""

from __future__ import annotations

from app.modules.allergies import models
from app.modules.allergies.api import router
from app.modules.allergies.capture import AllergiepassSchema
from app.modules.allergies.providers import (
    AllergySearch,
    AllergySummary,
    AllergyThea,
    AllergyTimeline,
    allergy_entity,
    allergy_export,
)
from app.plugins import Plugin

plugin = Plugin(
    name="allergies",
    router=router,
    models=models,
    entity_types=[allergy_entity],
    timeline_providers=[AllergyTimeline()],
    thea_providers=[AllergyThea()],
    capture_schemas=[AllergiepassSchema()],
    export_providers=[allergy_export],
    search_providers=[AllergySearch()],
    summary_providers=[AllergySummary()],
    description="Allergien und Unverträglichkeiten (wie erfasst)",
)
