from app.core.body import models
from app.core.body.api import router
from app.core.body.models import BodyOverride
from app.core.export.contract import ModelExportProvider
from app.plugins import Plugin

plugin = Plugin(
    name="body",
    router=router,
    models=models,
    export_providers=[ModelExportProvider(module="body", models=[BodyOverride])],
    description="Anatomical and body system navigation across the record",
)
