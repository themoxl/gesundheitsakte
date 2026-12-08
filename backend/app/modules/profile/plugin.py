"""Personal overview (Persönliche Übersicht): insurances and cards, care team, passports and where they are
kept. Base data stays in the core person row; the page reads the emergency data through the summary contract."""

from __future__ import annotations

from app.modules.profile import models
from app.modules.profile.api import router
from app.modules.profile.providers import (
    ProfileSearch,
    ProfileSummary,
    ProfileThea,
    care_entity,
    insurance_entity,
    pass_entity,
    profile_export,
)
from app.plugins import Plugin

plugin = Plugin(
    name="profile",
    router=router,
    models=models,
    entity_types=[insurance_entity, care_entity, pass_entity],
    thea_providers=[ProfileThea()],
    export_providers=[profile_export],
    search_providers=[ProfileSearch()],
    summary_providers=[ProfileSummary()],
    description="Persönliche Übersicht (Versicherungen und Karten, Behandler, Ausweise und Pässe)",
)
