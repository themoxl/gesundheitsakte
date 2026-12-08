from __future__ import annotations

from app.core.export.contract import ModelExportProvider
from app.core.links import models
from app.core.links.api import router
from app.core.links.models import Link
from app.plugins import Plugin

plugin = Plugin(
    name="links",
    router=router,
    models=models,
    export_providers=[ModelExportProvider(module="links", models=[Link])],
    description="Directed links between entities (diagnosis <- letter, procedure -> DICOM study)",
)
