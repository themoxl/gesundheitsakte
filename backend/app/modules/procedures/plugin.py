"""Procedures (Untersuchungen und Befunde): MRT, CT, Röntgen …, report documents, links to imaging studies."""

from __future__ import annotations

from app.modules.procedures import models
from app.modules.procedures.api import router
from app.modules.procedures.capture import BefundSchema
from app.modules.procedures.providers import (
    ProcedureSearch,
    ProcedureSummary,
    ProcedureThea,
    ProcedureTimeline,
    procedure_entity,
    procedure_export,
)
from app.plugins import Plugin

plugin = Plugin(
    name="procedures",
    router=router,
    models=models,
    entity_types=[procedure_entity],
    timeline_providers=[ProcedureTimeline()],
    thea_providers=[ProcedureThea()],
    capture_schemas=[BefundSchema()],
    export_providers=[procedure_export],
    search_providers=[ProcedureSearch()],
    summary_providers=[ProcedureSummary()],
    description="Untersuchungen und Befunde (Befundtext wörtlich)",
)
