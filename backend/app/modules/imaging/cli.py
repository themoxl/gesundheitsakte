"""CLI commands: ``app import-dicom <path> --person <slug>`` and ``app imaging-synthetic --out <dir>``."""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from sqlalchemy import select

from app.core.persons.models import Person
from app.i18n import translator
from app.plugins import CliCommand, CliContext

t = translator(__package__)


def _configure_import(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("path", help="CD-Ordner (mit/ohne DICOMDIR), ZIP-Datei oder einzelne DICOM-Datei")
    parser.add_argument("--person", required=True, help="Slug der Person (siehe Personen)")
    parser.add_argument("--no-thumbnails", action="store_true", help="Vorschaubilder erst bei Bedarf erzeugen")


def _run_import(args: argparse.Namespace, ctx: CliContext) -> int:
    from app.modules.imaging.importer import ImportInputError, ImportStats, import_paths

    path = Path(args.path).expanduser()
    with ctx.session() as session:
        person = session.scalar(select(Person).where(Person.slug == args.person))
        if person is None:
            print(t("cli.person_missing", "de", slug=args.person), file=sys.stderr)
            return 2

        def progress(stats: ImportStats, phase: str) -> None:
            if phase == "import" and stats.total:
                print(f"\r{phase}: {stats.processed}/{stats.total}", end="", flush=True)
            elif phase in ("scan", "index"):
                print(f"\n{phase} …", flush=True)

        try:
            stats = import_paths(
                session,
                person,
                ctx.settings,
                [path],
                progress=progress,
                thumbnails=not args.no_thumbnails,
                checkpoint=session.commit,  # a running server keeps accepting uploads meanwhile
            )
        except ImportInputError as exc:
            print(f"\n{exc}", file=sys.stderr)
            return 2
        session.commit()
    print()
    print(
        t(
            "cli.done",
            "de",
            new=stats.new_instances,
            duplicates=stats.duplicates,
            skipped=stats.skipped,
            errors=stats.errors,
            studies=len(stats.study_ids),
        )
    )
    return 0


def _configure_synthetic(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--out", required=True, help="Zielordner (wird angelegt)")
    parser.add_argument("--seed", default="synthetic", help="Startwert (gleicher Wert = gleiche UIDs)")
    parser.add_argument("--size", type=int, default=128, help="Matrixgröße in Pixeln (Vorgabe 128)")
    parser.add_argument("--slices", type=int, default=20, help="Schichten je Serie (Vorgabe 20)")
    parser.add_argument("--date", default=None, help="Untersuchungsdatum YYYY-MM-DD")
    parser.add_argument("--no-dicomdir", action="store_true", help="ohne DICOMDIR, Dateien mit .dcm")
    parser.add_argument("--no-compressed", action="store_true", help="keine komprimierte Serie")
    parser.add_argument("--no-presentation", action="store_true", help="ohne Presentation State")
    parser.add_argument("--color", action="store_true", help="zusätzlich Farbserien (RGB, YBR, Palette, JPEG)")
    parser.add_argument("--zip", action="store_true", help="zusätzlich <out>.zip schreiben")


def _run_synthetic(args: argparse.Namespace, _ctx: CliContext) -> int:
    from app.modules.imaging.synthetic import default_color_series, generate_study, write_zip

    out = Path(args.out).expanduser().resolve()
    study = generate_study(
        out,
        seed=args.seed,
        size=max(16, min(args.size, 512)),
        slices=max(2, min(args.slices, 200)),
        study_date=date.fromisoformat(args.date) if args.date else None,
        dicomdir=not args.no_dicomdir,
        compressed=not args.no_compressed,
        presentation=not args.no_presentation,
        color=default_color_series() if getattr(args, "color", False) else None,
    )
    print(t("cli.synthetic_done", "de", path=out, files=len(study.files)))
    if args.zip:
        archive = write_zip(out, out.with_suffix(".zip"))
        print(archive)
    return 0


cli_commands = [
    CliCommand(
        name="import-dicom",
        help="DICOM importieren (CD/DICOMDIR, Ordner, ZIP) für eine Person",
        configure=_configure_import,
        run=_run_import,
    ),
    CliCommand(
        name="imaging-synthetic",
        help="Synthetische DICOM-Studie (Kopf-Phantom) erzeugen",
        configure=_configure_synthetic,
        run=_run_synthetic,
    ),
]
