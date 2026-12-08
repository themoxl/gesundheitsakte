"""Registration of the checkups module (Vorsorge)."""

from __future__ import annotations

import argparse
import logging

from app.catalog import CatalogError
from app.modules.checkups import models
from app.modules.checkups.api import router
from app.modules.checkups.catalog import get_catalog, validate_catalog
from app.modules.checkups.providers import (
    CheckupReminders,
    CheckupSearch,
    CheckupSummary,
    CheckupThea,
    CheckupTimeline,
    checkup_entity,
    checkup_export,
    rule_entity,
)
from app.plugins import CliCommand, CliContext, Plugin, StartupContext

log = logging.getLogger(__name__)


def _startup(ctx: StartupContext) -> None:
    """Validate the catalog once at start (errors are logged; endpoints report them as 500)."""
    try:
        catalog = get_catalog(ctx.settings.catalog_dir)
    except CatalogError as exc:
        log.error("Checkup catalog not loaded: %s", exc)
        return
    log.info("Checkup catalog: %d files, %d rules", len(catalog.files), len(catalog.rules))


def _catalog_check(args: argparse.Namespace, ctx: CliContext) -> int:
    try:
        catalog = validate_catalog(ctx.settings.catalog_dir)
    except CatalogError as exc:
        print(f"FEHLER {exc}")
        return 1
    review = sum(1 for item in catalog.rules.values() if item.rule.needs_review)
    print(f"OK {len(catalog.files)} Dateien, {len(catalog.rules)} Regeln ({review} ungeprüft)")
    return 0


plugin = Plugin(
    name="checkups",
    router=router,
    models=models,
    entity_types=[checkup_entity, rule_entity],
    timeline_providers=[CheckupTimeline()],
    thea_providers=[CheckupThea()],
    reminder_providers=[CheckupReminders()],
    export_providers=[checkup_export],
    search_providers=[CheckupSearch()],
    summary_providers=[CheckupSummary()],
    cli_commands=[CliCommand(name="checkups-catalog-check", help="Vorsorge-Katalog (YAML) prüfen", run=_catalog_check)],
    startup=_startup,
    description="Vorsorge: catalog rules, due dates, children's check-ups, dental bonus booklet",
)
