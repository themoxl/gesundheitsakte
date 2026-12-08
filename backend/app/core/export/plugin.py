from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sqlalchemy import or_, select

from app.core.export.api import router
from app.core.export.service import export_filename, write_export
from app.core.persons.models import Person
from app.plugins import CliCommand, CliContext, Plugin


def _configure(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--person", default=None, help="Kurzname (slug) oder ID der Person; ohne = alle Personen")
    parser.add_argument("--format", choices=("json", "csv", "zip"), default="zip", help="json, csv (ZIP) oder zip")
    parser.add_argument("--out", type=Path, required=True, help="Zieldatei oder Ordner")
    parser.add_argument("--documents", action="store_true", help="Originaldateien mit in das ZIP legen")


def _run(args: argparse.Namespace, ctx: CliContext) -> int:
    with ctx.session() as session:
        person = None
        if args.person:
            person = session.scalar(select(Person).where(or_(Person.slug == args.person, Person.id == args.person)))
            if person is None:
                print(f"Person {args.person!r} nicht gefunden", file=sys.stderr)
                return 1
        out: Path = args.out.expanduser()
        if out.is_dir() or (not out.suffix and not out.exists()):
            out = out / export_filename(person, args.format)
        if args.documents and args.format != "zip":
            print("--documents geht nur mit --format zip", file=sys.stderr)
            return 1
        result = write_export(
            session,
            ctx.registry,
            out,
            args.format,
            person_id=person.id if person else None,
            include_documents=args.documents,
        )
    counts = f"{result.tables} Tabellen, {result.rows} Zeilen, {result.documents} Dateien"
    print(f"Export geschrieben: {result.path} ({counts})")
    return 0


plugin = Plugin(
    name="export",
    router=router,
    cli_commands=[
        CliCommand(name="export", help="Strukturierter Export (JSON, CSV, ZIP)", configure=_configure, run=_run)
    ],
    description="Structured data export: JSON, CSV per table, ZIP (optionally with originals); app export",
)
