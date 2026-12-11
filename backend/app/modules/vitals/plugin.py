"""Registration of the vitals module (measurements in the core observation table)."""

from __future__ import annotations

from app.modules.vitals import models
from app.modules.vitals.api import router
from app.modules.vitals.apple_health import JOB_TYPE, run_import_job
from app.modules.vitals.body import vitals_body_measurements
from app.modules.vitals.ingest import ADAPTERS
from app.modules.vitals.providers import (
    VitalsSearch,
    VitalsSummary,
    VitalsThea,
    VitalsTimeline,
    import_entity,
    measurement_entity,
    vitals_export,
)
from app.plugins import Plugin

plugin = Plugin(
    name="vitals",
    router=router,
    models=models,
    entity_types=[measurement_entity, import_entity],
    timeline_providers=[VitalsTimeline()],
    body_measurement_providers=[vitals_body_measurements],
    thea_providers=[VitalsThea()],
    ingest_adapters=ADAPTERS,
    export_providers=[vitals_export],
    search_providers=[VitalsSearch()],
    summary_providers=[VitalsSummary()],
    job_handlers={JOB_TYPE: run_import_job},
    description="Vital signs: quick capture, table import, Apple Health, ingest adapters, charts",
)
