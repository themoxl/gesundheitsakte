"""Registration of the medications module."""

from __future__ import annotations

import argparse
from pathlib import Path

from app.modules.medcommon import models as medcommon_models
from app.modules.medications import models
from app.modules.medications.api import router
from app.modules.medications.atc_import import AtcImportError, import_atc
from app.modules.medications.capture import BmpCaptureSchema, PlanPhotoSchema
from app.modules.medications.providers import (
    MedicationSearch,
    MedicationSummary,
    MedicationThea,
    MedicationTimeline,
    medication_entity,
    medication_export,
)
from app.plugins import CliCommand, CliContext, Plugin


def _configure_import(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("path", type=Path, help="ATC-GM-Datei des BfArM (xlsx, xls, csv oder txt)")
    parser.add_argument("--source-version", default=None, help="z. B. 'ATC-GM 2026' (wird mitgespeichert)")
    parser.add_argument("--replace", action="store_true", help="vorhandene ATC-Codes vorher löschen")


def _import_atc(args: argparse.Namespace, ctx: CliContext) -> int:
    with ctx.session() as session:
        try:
            count = import_atc(session, args.path, source_version=args.source_version, replace=args.replace)
        except AtcImportError as exc:
            print(f"FEHLER: {exc}")
            return 1
        session.commit()
    print(f"OK: {count} ATC-Codes importiert")
    return 0


plugin = Plugin(
    name="medications",
    router=router,
    models=[models, medcommon_models],
    entity_types=[medication_entity],
    timeline_providers=[MedicationTimeline()],
    thea_providers=[MedicationThea()],
    capture_schemas=[BmpCaptureSchema(), PlanPhotoSchema()],
    export_providers=[medication_export],
    search_providers=[MedicationSearch()],
    summary_providers=[MedicationSummary()],
    cli_commands=[
        CliCommand(
            name="import-atc",
            help="ATC-GM-Klassifikation (BfArM) für die Autovervollständigung importieren",
            configure=_configure_import,
            run=_import_atc,
        )
    ],
    description="Medications as prescribed, BMP scan, printable plan, ATC autocomplete",
)
