"""Emergency overview (Notfallübersicht): own emergency fields per person + summary sections of all modules."""

from __future__ import annotations

from app.modules.emergency import models
from app.modules.emergency.api import router
from app.modules.emergency.providers import (
    EmergencySearch,
    EmergencySummary,
    EmergencyThea,
    emergency_export,
    profile_entity,
)
from app.plugins import Plugin

plugin = Plugin(
    name="emergency",
    router=router,
    models=models,
    entity_types=[profile_entity],
    thea_providers=[EmergencyThea()],
    export_providers=[emergency_export],
    search_providers=[EmergencySearch()],
    summary_providers=[EmergencySummary()],
    description="Notfallübersicht (Organspende, Implantate, Verfügungen; Summary aller Module)",
)
