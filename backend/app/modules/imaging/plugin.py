"""Imaging module registration (discovered automatically)."""

from __future__ import annotations

import logging

from app.modules.imaging import models
from app.modules.imaging.api import router
from app.modules.imaging.cli import cli_commands
from app.modules.imaging.importer import IMPORT_JOB, import_job
from app.modules.imaging.providers import (
    ImagingSearch,
    ImagingSummary,
    ImagingThea,
    ImagingTimeline,
    comment_entity,
    imaging_body,
    imaging_export,
    series_entity,
    study_entity,
)
from app.modules.imaging.relocate import relocate_legacy_studies
from app.modules.imaging.storage import drop_stale_sessions
from app.plugins import Plugin, StartupContext

log = logging.getLogger(__name__)


def _startup(ctx: StartupContext) -> None:
    drop_stale_sessions(ctx.settings)  # abandoned chunked uploads (never committed)
    try:  # old UID folders -> readable names; never blocks the app start
        with ctx.db.session() as session:
            relocate_legacy_studies(session, ctx.settings)
    except Exception:
        log.exception("Renaming old imaging folders failed; the old paths keep working")


plugin = Plugin(
    name="imaging",
    router=router,
    models=models,
    entity_types=[study_entity, series_entity, comment_entity],
    timeline_providers=[ImagingTimeline()],
    body_providers=[imaging_body],
    thea_providers=[ImagingThea()],
    export_providers=[imaging_export],
    search_providers=[ImagingSearch()],
    summary_providers=[ImagingSummary()],
    job_handlers={IMPORT_JOB: import_job},
    cli_commands=cli_commands,
    startup=_startup,
    description="DICOM import, viewer (DICOM-Viewer port), review (marks, comments, checklist, progress), AI basket",
)
