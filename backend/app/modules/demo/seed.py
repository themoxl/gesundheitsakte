"""``app seed-demo``: fill a separate DATA_DIR with the fictional demo family.

Steps: safety check -> (reset) -> demo marker -> admin account (password printed once) -> persons ->
providers -> demo documents from ``demo/documents`` via ``store_document`` (so module seeders can link to
them by ``original_filename``) -> ``seed_demo(session, persons, today)`` of every module/core package that
has a ``demo.py`` (plugin order, failures isolated per module) -> reminder sync -> processing jobs -> summary.

Safety: a DATA_DIR is only seeded when it is empty or carries ``demo-marker.json``. ``--reset`` only wipes a
directory with a marker whose database contains nothing but demo persons and demo documents.
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import logging
import os
import pkgutil
import secrets
import shutil
import sqlite3
import stat
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings, default_data_dir
from app.db import utcnow
from app.modules.demo.family import DEMO_LABEL, DEMO_SLUGS, FAMILY, PROVIDERS
from app.modules.demo.paths import demo_dir, load_manifest
from app.plugins import CliContext, Registry

log = logging.getLogger(__name__)

MARKER_NAME = "demo-marker.json"
MARKER_VERSION = 1
SEED_PACKAGES = ("app.core", "app.modules")
OWN_PACKAGE = "app.modules.demo"


class SeedRefused(Exception):
    """The data directory must not be seeded (non-demo data, default directory, unfinished run)."""


# --- data directory inspection ---------------------------------------------------------------------
@dataclass
class DataDirState:
    marker: dict[str, Any] | None = None
    marker_invalid: bool = False
    users: int = 0
    persons: int = 0
    documents: int = 0
    person_slugs: list[str] = field(default_factory=list)
    document_hashes: list[str] = field(default_factory=list)
    library_files: int = 0

    @property
    def empty(self) -> bool:
        return not (self.users or self.persons or self.documents or self.library_files)

    @property
    def seeded(self) -> bool:
        return bool(self.marker and self.marker.get("seededAt"))


def marker_path(settings: Settings) -> Path:
    return settings.data_dir / MARKER_NAME


def read_marker(settings: Settings) -> dict[str, Any] | None:
    """The demo marker of a data directory (``None`` = not a demo directory)."""
    path = marker_path(settings)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"demo": False, "invalid": True}
    return data if isinstance(data, dict) else {"demo": False, "invalid": True}


def write_marker(settings: Settings, data: dict[str, Any]) -> None:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    marker_path(settings).write_text(text, encoding="utf-8")


def _count_files(directory: Path, limit: int = 1000) -> int:
    if not directory.is_dir():
        return 0
    count = 0
    for path in directory.rglob("*"):
        if path.is_file():
            count += 1
            if count >= limit:
                break
    return count


def inspect_data_dir(settings: Settings) -> DataDirState:
    """Look at a DATA_DIR without initialising it (plain sqlite3, SELECT only)."""
    state = DataDirState(library_files=_count_files(settings.library_dir))
    marker = read_marker(settings)
    if marker is not None:
        if marker.get("demo") is True:
            state.marker = marker
        else:
            state.marker_invalid = True
    if not settings.db_path.is_file():
        return state
    connection = sqlite3.connect(str(settings.db_path), timeout=30)
    try:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if "app_user" in tables:
            state.users = connection.execute("SELECT COUNT(*) FROM app_user").fetchone()[0]
        if "person" in tables:
            state.person_slugs = [row[0] for row in connection.execute("SELECT slug FROM person")]
            state.persons = len(state.person_slugs)
        if "document" in tables:
            state.document_hashes = [row[0] for row in connection.execute("SELECT sha256 FROM document")]
            state.documents = len(state.document_hashes)
    finally:
        connection.close()
    return state


def demo_hashes(manifest: dict[str, Any] | None) -> set[str]:
    if not manifest:
        return set()
    return {entry["sha256"] for entry in manifest.get("files", []) if entry.get("sha256")}


def check_allowed(settings: Settings, state: DataDirState, *, reset: bool, allow_default_dir: bool) -> str:
    """Return ``"fresh"``, ``"reset"`` or ``"already"`` - or raise :class:`SeedRefused`."""
    if not allow_default_dir and settings.data_dir == default_data_dir().expanduser().resolve():
        raise SeedRefused(
            "GA_DATA_DIR zeigt auf den Standard-Datenordner. Demo-Daten bitte in einen eigenen Ordner legen "
            "(z. B. GA_DATA_DIR=%TEMP%\\ga-demo) oder --allow-default-dir angeben."
        )
    if state.marker_invalid:
        raise SeedRefused(f"{MARKER_NAME} ist beschädigt oder keine Demo-Markierung - Abbruch.")
    if state.marker is None:
        if not state.empty:
            raise SeedRefused(
                "GA_DATA_DIR enthält bereits Daten, die keine Demo-Daten sind (Konten, Personen, Dokumente oder "
                "Dateien in library/). Es wird nichts verändert. Für die Demo einen leeren Ordner verwenden."
            )
        if reset:
            log.info("Demo reset requested on an empty data directory - seeding fresh")
        return "fresh"
    if reset:
        # demo = the family, the manifest documents and whatever the seeders created (recorded in the marker)
        known_slugs = DEMO_SLUGS | set(state.marker.get("personSlugs") or [])
        known_hashes = demo_hashes(load_manifest()) | set(state.marker.get("documentHashes") or [])
        foreign_persons = [slug for slug in state.person_slugs if slug not in known_slugs]
        foreign_documents = [h for h in state.document_hashes if h not in known_hashes]
        if foreign_persons or foreign_documents:
            raise SeedRefused(
                f"--reset abgelehnt: Der Demo-Ordner enthält {len(foreign_persons)} weitere Person(en) und "
                f"{len(foreign_documents)} Dokument(e), die nicht zur Demo gehören. Bitte von Hand prüfen."
            )
        return "reset"
    if state.seeded:
        return "already"
    raise SeedRefused("Ein früherer Demo-Lauf wurde nicht beendet. Mit --reset neu anlegen.")


def _force_remove(func: Callable[..., Any], path: str, _exc: BaseException) -> None:
    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)  # originals are stored read-only
    func(path)


def wipe_data_dir(settings: Settings) -> None:
    """Delete database, originals and derived files of a demo directory (marker and secret stay)."""
    base = settings.db_path
    for path in (base, base.with_name(base.name + "-wal"), base.with_name(base.name + "-shm")):
        if path.exists():
            path.unlink()
    for directory in (settings.library_dir, settings.derived_dir, settings.tmp_dir, settings.backups_dir):
        if directory.is_dir():
            shutil.rmtree(directory, onexc=_force_remove)


# --- seeding ---------------------------------------------------------------------------------------
@dataclass
class SeedOptions:
    reset: bool = False
    today: date | None = None
    username: str = "admin"
    password: str | None = None  # None -> generated and printed once
    documents: bool = True
    jobs: bool = True
    allow_default_dir: bool = False
    packages: Sequence[str] = SEED_PACKAGES


@dataclass
class ModuleResult:
    module: str  # import path of the demo module, e.g. "app.modules.labs.demo"
    status: str  # ok | failed | skipped
    error: str | None = None


@dataclass
class SeedReport:
    outcome: str  # seeded | already
    data_dir: Path
    username: str = ""
    password: str | None = None  # only when generated in this run
    user_created: bool = False
    persons: dict[str, str] = field(default_factory=dict)
    providers: dict[str, str] = field(default_factory=dict)
    modules: list[ModuleResult] = field(default_factory=list)
    documents_new: int = 0
    documents_duplicate: int = 0
    documents_failed: list[str] = field(default_factory=list)
    documents_skipped: str | None = None
    reminders_created: int = 0
    jobs_run: int = 0
    jobs_failed: int = 0


def discover_seeders(registry: Registry, packages: Sequence[str] = SEED_PACKAGES) -> list[str]:
    """Import paths ``<package>.<name>.demo`` of registered plugins, in plugin (registry) order."""
    order = {id(plugin): index for index, plugin in enumerate(registry.plugins)}
    found: list[tuple[int, str]] = []
    for package_name in packages:
        try:
            package = importlib.import_module(package_name)
        except ImportError:
            continue
        for info in pkgutil.iter_modules(package.__path__):
            name = f"{package_name}.{info.name}"
            if not info.ispkg or info.name.startswith("_") or name == OWN_PACKAGE:
                continue
            if importlib.util.find_spec(f"{name}.demo") is None:
                continue
            plugin = None
            if importlib.util.find_spec(f"{name}.plugin") is not None:
                plugin = getattr(importlib.import_module(f"{name}.plugin"), "plugin", None)
            if plugin is None or id(plugin) not in order:
                log.info("Skipping demo seeder of %s (plugin not registered)", name)
                continue
            found.append((order[id(plugin)], f"{name}.demo"))
    return [name for _, name in sorted(found)]


def run_module_seeders(
    session: Session, registry: Registry, persons: dict[str, str], today: date, packages: Sequence[str]
) -> list[ModuleResult]:
    results: list[ModuleResult] = []
    for module_name in discover_seeders(registry, packages):
        try:
            module = importlib.import_module(module_name)
            seed = getattr(module, "seed_demo", None)
            if not callable(seed):
                results.append(ModuleResult(module_name, "skipped", "no seed_demo()"))
                continue
            seed(session, dict(persons), today)
            session.commit()
            results.append(ModuleResult(module_name, "ok"))
        except Exception as exc:  # one broken module must not break the demo
            session.rollback()
            message = f"{type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''}".strip(": ")
            log.warning("Demo seeder %s failed (%s)", module_name, type(exc).__name__)
            log.debug("Demo seeder failure", exc_info=exc)
            results.append(ModuleResult(module_name, "failed", message[:300]))
    return results


def _ensure_admin(session: Session, username: str, password: str | None) -> tuple[str, str | None, bool]:
    from app.core.auth import service as auth

    existing = auth.get_user_by_username(session, username)
    if existing is not None:
        return existing.id, None, False
    generated = password is None
    password = password or secrets.token_urlsafe(12)
    user = auth.create_user(session, username, password, role="admin", display_name="Demo-Verwaltung")
    return user.id, password if generated else None, True


def _ensure_persons(session: Session) -> dict[str, str]:
    from app.core.persons.models import Person

    persons: dict[str, str] = {}
    for order, demo in enumerate(FAMILY):
        person = session.scalar(select(Person).where(Person.slug == demo.slug))
        if person is None:
            person = Person(
                display_name=demo.display_name,
                slug=demo.slug,
                birth_date=demo.birth_date,
                sex_for_reference=demo.sex_for_reference,
                blood_group=demo.blood_group,
                color=demo.color,
                emergency_contacts=list(demo.emergency_contacts),
                notes=f"{DEMO_LABEL}. Fiktive Person der Demo-Familie.",
                sort_order=order,
            )
            session.add(person)
            session.flush()
        persons[demo.key] = person.id
    return persons


def _ensure_providers(session: Session) -> dict[str, str]:
    from app.core.providers.models import Provider

    providers: dict[str, str] = {}
    for demo in PROVIDERS:
        provider = session.scalar(select(Provider).where(Provider.name == demo.name))
        if provider is None:
            provider = Provider(
                name=demo.name,
                kind=demo.kind,
                specialty=demo.specialty,
                address=demo.address,
                phone=demo.phone,
                notes=demo.notes,
            )
            session.add(provider)
            session.flush()
        providers[demo.key] = provider.id
    return providers


def upload_documents(
    session: Session,
    manifest: dict[str, Any],
    directory: Path,
    persons: dict[str, str],
    providers: dict[str, str],
    user_id: str | None,
    report: SeedReport,
) -> None:
    from app.core.documents.service import store_document
    from app.core.persons.models import Person

    for entry in manifest.get("files", []):
        if entry.get("type") != "document":
            continue
        person_id = persons.get(entry.get("person", ""))
        person = session.get(Person, person_id) if person_id else None
        path = directory / entry["file"]
        if person is None or not path.is_file():
            report.documents_failed.append(entry["file"])
            continue
        try:
            stored = store_document(
                session,
                person,
                path,
                filename=path.name,
                kind=entry.get("kind") or "other",
                title=entry.get("title") or path.stem,
                document_date=date.fromisoformat(entry["documentDate"]) if entry.get("documentDate") else None,
                provider_id=providers.get(entry.get("provider") or ""),
                uploaded_by=user_id,
            )
            session.commit()
        except Exception as exc:
            session.rollback()
            log.warning("Demo document %s could not be stored (%s)", entry["file"], type(exc).__name__)
            report.documents_failed.append(entry["file"])
            continue
        if stored.duplicate:
            report.documents_duplicate += 1
        else:
            report.documents_new += 1


def sync_all_reminders(session: Session, registry: Registry, persons: dict[str, str]) -> int:
    try:
        from app.core.reminders.service import sync_reminders
    except ImportError:
        return 0
    created = 0
    for person_id in persons.values():
        try:
            created += int(sync_reminders(session, registry, person_id) or 0)
            session.commit()
        except Exception as exc:
            session.rollback()
            log.warning("Reminder sync failed during demo seeding (%s)", type(exc).__name__)
    return created


def run_jobs(ctx: CliContext) -> tuple[int, int]:
    from app.core.jobs.models import Job
    from app.core.jobs.service import JobRunner

    runner = JobRunner(ctx.db, ctx.registry, ctx.settings)
    ran = runner.run_until_idle()
    with ctx.session() as session:
        failed = session.scalar(select(func.count()).select_from(Job).where(Job.status == "failed")) or 0
        retry = (
            session.scalar(select(func.count()).select_from(Job).where(Job.status == "queued", Job.attempts > 0)) or 0
        )
    return ran, int(failed) + int(retry)


def seed_demo_data(ctx: CliContext, options: SeedOptions) -> SeedReport:
    """Seed ``ctx.settings.data_dir``. Raises :class:`SeedRefused` before touching anything unsafe."""
    settings = ctx.settings
    state = inspect_data_dir(settings)
    decision = check_allowed(settings, state, reset=options.reset, allow_default_dir=options.allow_default_dir)
    report = SeedReport(outcome="already" if decision == "already" else "seeded", data_dir=settings.data_dir)
    if decision == "already":
        return report
    if decision == "reset":
        wipe_data_dir(settings)
    today = options.today or date.today()
    marker: dict[str, Any] = {
        "demo": True,
        "version": MARKER_VERSION,
        "label": DEMO_LABEL,
        "createdAt": utcnow().isoformat(),
        "seededAt": None,
        "today": today.isoformat(),
    }
    write_marker(settings, marker)

    with ctx.session() as session:
        user_id, password, created = _ensure_admin(session, options.username, options.password)
        report.username, report.password, report.user_created = options.username, password, created
        report.persons = _ensure_persons(session)
        report.providers = _ensure_providers(session)
        session.commit()

        # Documents first, so module seeders may link to them (``Document.original_filename``).
        if options.documents:
            directory = demo_dir()
            manifest = load_manifest(directory)
            if manifest is None:
                report.documents_skipped = f"kein Demo-Satz gefunden ({directory / 'manifest.json'})"
            else:
                upload_documents(session, manifest, directory, report.persons, report.providers, user_id, report)
        else:
            report.documents_skipped = "--no-documents"

        report.modules = run_module_seeders(session, ctx.registry, report.persons, today, options.packages)
        report.reminders_created = sync_all_reminders(session, ctx.registry, report.persons)

    if options.jobs:
        report.jobs_run, report.jobs_failed = run_jobs(ctx)

    from app.core.documents.models import Document
    from app.core.persons.models import Person

    with ctx.session() as session:
        person_slugs = sorted(session.scalars(select(Person.slug)))
        document_hashes = sorted(session.scalars(select(Document.sha256)))
    marker.update(
        personSlugs=person_slugs,
        documentHashes=document_hashes,
    )
    marker.update(
        seededAt=utcnow().isoformat(),
        persons=len(report.persons),
        providers=len(report.providers),
        documents=report.documents_new + report.documents_duplicate,
        modules={
            "ok": [m.module for m in report.modules if m.status == "ok"],
            "failed": [m.module for m in report.modules if m.status == "failed"],
        },
    )
    write_marker(settings, marker)
    log.info(
        "Demo data seeded (%d persons, %d modules, %d documents)",
        len(report.persons),
        len(report.modules),
        report.documents_new,
    )
    return report


# --- CLI -------------------------------------------------------------------------------------------
def configure(parser: Any) -> None:
    parser.add_argument("--reset", action="store_true", help="Demo-Ordner leeren und neu anlegen (nur Demo-Daten)")
    parser.add_argument("--today", type=date.fromisoformat, default=None, help="Stichtag YYYY-MM-DD (Standard: heute)")
    parser.add_argument("--username", default="admin", help="Benutzername des Demo-Verwalters (Standard: admin)")
    parser.add_argument("--password-stdin", action="store_true", help="Passwort von stdin lesen statt erzeugen")
    parser.add_argument("--no-documents", action="store_true", help="keine Demo-Dokumente hochladen")
    parser.add_argument("--no-jobs", action="store_true", help="Verarbeitungsjobs nicht sofort ausführen")
    parser.add_argument(
        "--allow-default-dir", action="store_true", help="auch in den Standard-Datenordner schreiben (nicht empfohlen)"
    )


def _module_label(name: str) -> str:
    parts = name.split(".")
    return parts[-2] if len(parts) >= 2 else name


def print_report(report: SeedReport, out: Any = None) -> None:
    out = out or sys.stdout

    def line(text: str = "") -> None:
        print(text, file=out)

    if report.outcome == "already":
        line(f"Demo-Daten sind in {report.data_dir} bereits angelegt. Mit --reset neu anlegen.")
        return
    ok = [_module_label(m.module) for m in report.modules if m.status == "ok"]
    failed = [m for m in report.modules if m.status == "failed"]
    skipped = [m for m in report.modules if m.status == "skipped"]
    line(f"Demo-Daten angelegt in {report.data_dir}  ({DEMO_LABEL})")
    line(f"  Personen:       {len(report.persons)} ({', '.join(p.display_name for p in FAMILY)})")
    line(f"  Einrichtungen:  {len(report.providers)}")
    line(f"  Module:         {len(ok)} ok" + (f" ({', '.join(ok)})" if ok else " (keine demo.py gefunden)"))
    for module in failed:
        line(f"    Fehler in {_module_label(module.module)}: {module.error}")
    for module in skipped:
        line(f"    übersprungen: {_module_label(module.module)} ({module.error})")
    if report.documents_skipped:
        line(f"  Dokumente:      übersprungen ({report.documents_skipped})")
    else:
        text = f"{report.documents_new} neu, {report.documents_duplicate} schon vorhanden"
        if report.documents_failed:
            text += f", {len(report.documents_failed)} fehlgeschlagen ({', '.join(report.documents_failed)})"
        line(f"  Dokumente:      {text}")
    line(f"  Erinnerungen:   {report.reminders_created} neu")
    line(f"  Jobs:           {report.jobs_run} ausgeführt, {report.jobs_failed} fehlgeschlagen")
    line()
    if report.password:
        line(f'Anmeldung: Benutzer "{report.username}", Passwort: {report.password}')
        line("Das Passwort wird nur dieses eine Mal angezeigt.")
    elif report.user_created:
        line(f'Anmeldung: Benutzer "{report.username}" mit dem angegebenen Passwort.')
    else:
        line(f'Anmeldung: vorhandener Benutzer "{report.username}".')
    line("Start: app serve  (dann http://127.0.0.1:8000 öffnen)")


def run(args: Any, ctx: CliContext) -> int:
    password = None
    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
        if len(password) < 8:
            print("Passwort zu kurz (mindestens 8 Zeichen).", file=sys.stderr)
            return 1
    options = SeedOptions(
        reset=args.reset,
        today=args.today,
        username=args.username,
        password=password,
        documents=not args.no_documents,
        jobs=not args.no_jobs,
        allow_default_dir=args.allow_default_dir,
    )
    try:
        report = seed_demo_data(ctx, options)
    except SeedRefused as exc:
        print(f"Abbruch: {exc}", file=sys.stderr)
        return 2
    except PermissionError:
        print("Abbruch: Dateien sind gesperrt - läuft der Server noch? Bitte zuerst stoppen.", file=sys.stderr)
        return 2
    print_report(report)
    failed = any(m.status == "failed" for m in report.modules) or bool(report.documents_failed)
    return 1 if failed else 0
