from __future__ import annotations

from app.core.persons import models
from app.core.persons.api import router
from app.core.persons.providers import PersonExport, PersonSearch, PersonSummary, person_entity
from app.plugins import Plugin

plugin = Plugin(
    name="persons",
    router=router,
    models=models,
    entity_types=[person_entity],
    export_providers=[PersonExport()],
    search_providers=[PersonSearch()],
    summary_providers=[PersonSummary()],
    description="Family members (person switcher, colours, emergency data)",
)
