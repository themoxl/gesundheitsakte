from __future__ import annotations

from app.core.export.contract import ModelExportProvider
from app.core.notes import models
from app.core.notes.api import router
from app.core.notes.models import Note
from app.core.notes.providers import NoteSearch, NoteThea, note_title
from app.entities import EntityType
from app.plugins import Plugin

plugin = Plugin(
    name="notes",
    router=router,
    models=models,
    entity_types=[EntityType(name="note", model=Note, label=lambda n: note_title(n, 40), url="/notes?note={id}")],
    export_providers=[ModelExportProvider(module="notes", models=[Note])],
    search_providers=[NoteSearch()],
    thea_providers=[NoteThea()],
    description="Notes on any entity, with anchors, levels, tags and version-based conflict check",
)
