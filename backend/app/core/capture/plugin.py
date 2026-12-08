from __future__ import annotations

from app.core.capture import models
from app.core.capture.api import router
from app.core.capture.extract import EXTRACT_JOB, extract_job
from app.core.capture.models import Capture
from app.core.capture.thea_provider import CaptureTheaProvider
from app.core.export.contract import ModelExportProvider
from app.entities import EntityType
from app.plugins import Plugin

plugin = Plugin(
    name="capture",
    router=router,
    models=models,
    entity_types=[EntityType(name="capture", model=Capture, label=lambda c: c.kind, url="/capture/{id}")],
    export_providers=[ModelExportProvider(module="capture", models=[Capture])],
    thea_providers=[CaptureTheaProvider()],
    job_handlers={EXTRACT_JOB: extract_job},
    description="Capture & review pipeline (Erfassen und Prüfen)",
)
