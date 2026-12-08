from __future__ import annotations

import argparse
import logging

from app.catalog import CatalogError
from app.core.export.contract import ModelExportProvider
from app.core.observations import models
from app.core.observations.api import router
from app.core.observations.catalog import load_observation_catalog, validate_catalog
from app.core.observations.models import CodeAlias, Observation, ObservationCode, UnitAlias
from app.entities import EntityType
from app.plugins import CliCommand, CliContext, Plugin, StartupContext

log = logging.getLogger(__name__)


def _load_catalog(ctx: StartupContext) -> None:
    with ctx.db.session() as session:
        try:
            counts = load_observation_catalog(session, ctx.settings.catalog_dir)
        except CatalogError as exc:
            session.rollback()
            log.error("Observation catalog not loaded: %s", exc)
            return
        session.commit()
    log.info("Observation catalog: %(files)d files, %(codes)d codes, %(units)d unit aliases", counts)


def _catalog_check(args: argparse.Namespace, ctx: CliContext) -> int:
    try:
        files = validate_catalog(ctx.settings.catalog_dir)
    except CatalogError as exc:
        print(f"Katalogfehler: {exc}")
        return 1
    print(f"OK: {len(files)} Datei(en), {sum(len(f.codes) for _, f in files)} Codes")
    return 0


plugin = Plugin(
    name="observations",
    router=router,
    models=models,
    entity_types=[
        EntityType(name="observation", model=Observation, label=lambda o: o.code or o.raw_name or ""),
        EntityType(
            name="observation_code",
            model=ObservationCode,
            person_attr=None,
            label=lambda c: (c.names or {}).get("de", c.id),
        ),
    ],
    export_providers=[
        ModelExportProvider(
            module="observations", models=[Observation], global_models=[ObservationCode, CodeAlias, UnitAlias]
        )
    ],
    cli_commands=[CliCommand(name="catalog-check", help="Beobachtungs-Katalog (YAML) prüfen", run=_catalog_check)],
    startup=_load_catalog,
    description="Measurements (labs + vitals), observation catalog, units",
)
