"""Immunizations (Impfbuch): entries as recorded, catalog-based status per disease, booster reminders."""

from __future__ import annotations

import logging

from app.modules.immunizations import models
from app.modules.immunizations.api import router
from app.modules.immunizations.capture import ImpfbuchPageSchema
from app.modules.immunizations.catalog import get_catalog
from app.modules.immunizations.providers import (
    BoosterReminders,
    ImmunizationSearch,
    ImmunizationSummary,
    ImmunizationThea,
    ImmunizationTimeline,
    immunization_entity,
    immunization_export,
)
from app.plugins import Plugin, StartupContext

log = logging.getLogger(__name__)


def _startup(ctx: StartupContext) -> None:
    catalog = get_catalog(ctx.settings.catalog_dir)
    log.info(
        "Immunization catalog: %d targets, %d products, %d rules",
        len(catalog.targets),
        len(catalog.products),
        len(catalog.rules),
    )


plugin = Plugin(
    name="immunizations",
    router=router,
    models=models,
    entity_types=[immunization_entity],
    timeline_providers=[ImmunizationTimeline()],
    thea_providers=[ImmunizationThea()],
    capture_schemas=[ImpfbuchPageSchema()],
    reminder_providers=[BoosterReminders()],
    export_providers=[immunization_export],
    search_providers=[ImmunizationSearch()],
    summary_providers=[ImmunizationSummary()],
    startup=_startup,
    description="Impfbuch mit Katalogregeln (STIKO) und Auffrisch-Erinnerungen",
)
