"""Conditions (Diagnosen): diagnoses as recorded, optional ICD-10-GM code as printed, ICD-10-GM import."""

from __future__ import annotations

import argparse
from pathlib import Path

from app.modules.conditions import models
from app.modules.conditions.api import router
from app.modules.conditions.capture import ArztbriefSchema
from app.modules.conditions.providers import (
    ConditionSearch,
    ConditionSummary,
    ConditionThea,
    ConditionTimeline,
    condition_body,
    condition_entity,
    condition_export,
    t,
)
from app.plugins import CliCommand, CliContext, Plugin


def _configure_import(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("path", help="BfArM ClaML-XML, *_kodes.txt (Systematik) oder ZIP")
    parser.add_argument("--version", default=None, help="Version überschreiben, z. B. 2026")


def _import_icd(args: argparse.Namespace, ctx: CliContext) -> int:
    from app.modules.conditions.icd10gm import Icd10gmImportError, import_file

    try:
        with ctx.session() as session:
            result = import_file(session, Path(args.path), args.version)
            session.commit()
    except Icd10gmImportError as exc:
        print(t("cli.failed", "de", error=str(exc)))
        return 1
    print(t("cli.imported", "de", count=result.count, version=result.version or "?", format=result.source_format))
    return 0


plugin = Plugin(
    name="conditions",
    router=router,
    models=models,
    entity_types=[condition_entity],
    timeline_providers=[ConditionTimeline()],
    body_providers=[condition_body],
    thea_providers=[ConditionThea()],
    capture_schemas=[ArztbriefSchema()],
    export_providers=[condition_export],
    search_providers=[ConditionSearch()],
    summary_providers=[ConditionSummary()],
    cli_commands=[
        CliCommand(
            name="import-icd10gm",
            help="ICD-10-GM (BfArM) für die Code-Suche importieren",
            configure=_configure_import,
            run=_import_icd,
        )
    ],
    description="Diagnosen (Diagnosen laut Befund, ICD-10-GM optional)",
)
