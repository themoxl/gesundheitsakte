"""Labs module: lab reports, values (core ``observation`` table), capture schema, CSV import, matrix, trends,
derived markers. Registration point (discovered automatically)."""

from __future__ import annotations

import argparse
import logging

from app.catalog import CatalogError
from app.core.observations.catalog import validate_catalog
from app.modules.labs import models
from app.modules.labs.api import router
from app.modules.labs.body import lab_body_measurements
from app.modules.labs.capture import LabReportSchema
from app.modules.labs.derived import load_markers
from app.modules.labs.providers import (
    LabSearch,
    LabSummary,
    LabThea,
    LabTimeline,
    lab_export,
    lab_marker_entity,
    lab_report_entity,
)
from app.plugins import CliCommand, CliContext, Plugin, StartupContext

log = logging.getLogger(__name__)


def check_catalog(settings) -> list[str]:
    """Problems of ``catalog/derived`` (unknown input codes, formula errors). Empty list = fine."""
    problems: list[str] = []
    try:
        markers = load_markers(settings.catalog_dir)
    except CatalogError as exc:
        return [str(exc)]
    try:
        known = {code.id for _, data in validate_catalog(settings.catalog_dir) for code in data.codes}
    except CatalogError as exc:
        return [str(exc)]
    for marker in markers:
        missing = sorted(marker.all_codes() - known)
        if missing:
            problems.append(f"marker {marker.id}: unknown codes {', '.join(missing)}")
    return problems


def _startup(ctx: StartupContext) -> None:
    problems = check_catalog(ctx.settings)
    if problems:
        log.warning("Derived lab markers: %d problem(s): %s", len(problems), "; ".join(problems))


def _labs_check(args: argparse.Namespace, ctx: CliContext) -> int:
    problems = check_catalog(ctx.settings)
    if problems:
        for problem in problems:
            print(f"Fehler: {problem}")
        return 1
    print(f"OK: {len(load_markers(ctx.settings.catalog_dir))} berechnete Marker")
    return 0


plugin = Plugin(
    name="labs",
    router=router,
    models=models,
    entity_types=[lab_report_entity, lab_marker_entity],
    timeline_providers=[LabTimeline()],
    body_measurement_providers=[lab_body_measurements],
    thea_providers=[LabThea()],
    capture_schemas=[LabReportSchema()],
    export_providers=[lab_export],
    search_providers=[LabSearch()],
    summary_providers=[LabSummary()],
    cli_commands=[
        CliCommand(name="labs-check", help="Berechnete Labor-Marker (catalog/derived) prüfen", run=_labs_check)
    ],
    startup=_startup,
    description="Lab reports and values, capture schema, CSV import, matrix, trends, derived markers",
)
