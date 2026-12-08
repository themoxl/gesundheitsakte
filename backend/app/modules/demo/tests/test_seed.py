"""``app seed-demo``: fresh seed, idempotency, reset, refusal on non-demo data, module isolation."""

from __future__ import annotations

import hashlib
import io
import sys
import textwrap
from collections.abc import Iterator
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.config import REPO_ROOT, Settings, get_settings
from app.core.auth.models import User
from app.core.auth.service import get_user_by_username, verify_password
from app.core.documents.contract import DOCUMENT_KINDS
from app.core.documents.models import Document
from app.core.persons.models import Person
from app.core.providers.models import Provider
from app.modules._template.plugin import plugin as template_plugin
from app.modules.demo import seed as seed_module
from app.modules.demo.family import FAMILY, PROVIDERS
from app.modules.demo.paths import demo_dir, load_manifest
from app.modules.demo.seed import (
    MARKER_NAME,
    SeedOptions,
    SeedRefused,
    read_marker,
    seed_demo_data,
)
from app.plugins import CliContext, Plugin, Registry

TODAY = date(2026, 12, 3)


def make_settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        worker_enabled=False,
        catalog_dir=REPO_ROOT / "catalog",
        frontend_dist=tmp_path / "no-frontend",
        secret_key="test-secret-key-0123456789abcdef0123456789",
    )


@pytest.fixture
def make_ctx(tmp_path: Path) -> Iterator:
    contexts: list[CliContext] = []

    def factory(*extra: Plugin) -> CliContext:
        ctx = CliContext(settings=make_settings(tmp_path), registry=Registry.discover(extra=[template_plugin, *extra]))
        contexts.append(ctx)
        return ctx

    yield factory
    for ctx in contexts:
        if ctx._db is not None:
            ctx._db.dispose()


def test_seed_fresh_data_dir(make_ctx) -> None:
    ctx = make_ctx()
    report = seed_demo_data(ctx, SeedOptions(today=TODAY, password="demo-pass-123"))
    assert report.outcome == "seeded"
    assert set(report.persons) == {"mara", "jonas", "lina", "paul"}
    assert set(report.providers) == {p.key for p in PROVIDERS}
    assert [m for m in report.modules if m.status == "failed"] == []
    manifest = load_manifest()
    assert manifest is not None
    documents = [e for e in manifest["files"] if e["type"] == "document"]
    assert report.documents_new == len(documents) == 10
    assert report.documents_failed == []
    assert report.jobs_run >= len(documents) and report.jobs_failed == 0

    with ctx.session() as session:
        persons = {p.slug: p for p in session.scalars(select(Person))}
        for demo in FAMILY:
            assert persons[demo.slug].birth_date == demo.birth_date
            assert persons[demo.slug].display_name == demo.display_name
        mara = persons["mara-beispiel"]
        names = {e["file"].rsplit("/", 1)[-1] for e in documents}
        docs = [d for d in session.scalars(select(Document)) if d.original_filename in names]
        assert len(docs) == 10 and all(d.status == "ready" for d in docs)
        assert {d.person_id for d in docs if d.original_filename == "labor-klassisch.pdf"} == {mara.id}
        classic = next(d for d in docs if d.original_filename == "labor-klassisch.pdf")
        assert classic.text_source == "text_layer" and classic.document_date == date(2026, 3, 12)
        assert classic.provider_id == report.providers["labor"]
        user = get_user_by_username(session, "admin")
        assert user is not None and user.role == "admin" and verify_password(user.password_hash, "demo-pass-123")
        assert session.scalar(select(func.count()).select_from(Provider)) >= len(PROVIDERS)

    marker = read_marker(ctx.settings)
    assert marker is not None and marker["demo"] is True and marker["seededAt"] and marker["today"] == "2026-12-03"


def test_seed_again_reports_and_reset_reseeds(make_ctx) -> None:
    ctx = make_ctx()
    first = seed_demo_data(ctx, SeedOptions(today=TODAY, jobs=False))
    assert first.password and len(first.password) >= 12  # generated, printed once
    ctx._db.dispose()  # type: ignore[union-attr]

    again = seed_demo_data(make_ctx(), SeedOptions(today=TODAY))
    assert again.outcome == "already"

    reset_ctx = make_ctx()
    reset = seed_demo_data(reset_ctx, SeedOptions(reset=True, today=TODAY, jobs=False))
    assert reset.outcome == "seeded" and reset.documents_new == 10
    assert reset.password and reset.password != first.password
    with reset_ctx.session() as session:
        assert session.scalar(select(func.count()).select_from(Person)) == 4
        assert session.scalar(select(func.count()).select_from(User)) >= 1


def test_refuses_data_dir_with_real_data(make_ctx) -> None:
    ctx = make_ctx()
    from app.core.auth.service import create_user

    with ctx.session() as session:
        create_user(session, "jemand", "synthetic-pass-123", role="admin")
        session.commit()
    ctx._db.dispose()  # type: ignore[union-attr]
    for reset in (False, True):
        with pytest.raises(SeedRefused):
            seed_demo_data(make_ctx(), SeedOptions(today=TODAY, reset=reset))
    assert not (ctx.settings.data_dir / MARKER_NAME).exists()
    check = make_ctx()
    with check.session() as session:
        assert session.scalar(select(func.count()).select_from(User)) == 1
        assert session.scalar(select(func.count()).select_from(Person)) == 0


def test_reset_refuses_when_foreign_person_was_added(make_ctx) -> None:
    ctx = make_ctx()
    seed_demo_data(ctx, SeedOptions(today=TODAY, documents=False, jobs=False))
    with ctx.session() as session:
        session.add(Person(display_name="Fremde Person", slug="fremde-person"))
        session.commit()
    ctx._db.dispose()  # type: ignore[union-attr]
    with pytest.raises(SeedRefused, match="--reset"):
        seed_demo_data(make_ctx(), SeedOptions(reset=True, today=TODAY))
    check = make_ctx()
    with check.session() as session:
        assert session.scalar(select(func.count()).select_from(Person)) == 5


def test_refuses_default_data_dir(make_ctx, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = make_ctx()
    monkeypatch.setattr(seed_module, "default_data_dir", lambda: ctx.settings.data_dir)
    with pytest.raises(SeedRefused, match="Standard-Datenordner"):
        seed_demo_data(ctx, SeedOptions(today=TODAY))
    report = seed_demo_data(ctx, SeedOptions(today=TODAY, allow_default_dir=True, documents=False, jobs=False))
    assert report.outcome == "seeded"


def test_module_seeders_are_isolated(make_ctx, tmp_path: Path) -> None:
    """A failing ``seed_demo`` is rolled back and reported; the others still run (plugin order)."""
    root = tmp_path / "pkgs"
    package = root / "demofake"
    files = {
        "__init__.py": "",
        "alpha/__init__.py": "",
        "alpha/plugin.py": "from app.plugins import Plugin\nplugin = Plugin(name='fake_alpha')\n",
        "alpha/demo.py": """
            from app.core.providers.models import Provider
            def seed_demo(session, persons, today):
                assert set(persons) == {'mara', 'jonas', 'lina', 'paul'} and today.year == 2026
                session.add(Provider(name='Alpha Demo', kind='sonstige'))
        """,
        "beta/__init__.py": "",
        "beta/plugin.py": "from app.plugins import Plugin\nplugin = Plugin(name='fake_beta')\n",
        "beta/demo.py": """
            from app.core.providers.models import Provider
            def seed_demo(session, persons, today):
                session.add(Provider(name='Beta Demo', kind='sonstige'))
                session.flush()
                raise ValueError('kaputt')
        """,
        "gamma/__init__.py": "",
        "gamma/plugin.py": "from app.plugins import Plugin\nplugin = Plugin(name='fake_gamma')\n",
        "gamma/demo.py": "VALUE = 1\n",
        "unregistered/__init__.py": "",
        "unregistered/demo.py": "def seed_demo(session, persons, today):\n    raise AssertionError('must not run')\n",
    }
    for name, content in files.items():
        path = package / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(content), encoding="utf-8")
    sys.path.insert(0, str(root))
    try:
        import importlib

        plugins = [importlib.import_module(f"demofake.{n}.plugin").plugin for n in ("alpha", "beta", "gamma")]
        ctx = make_ctx(*plugins)
        report = seed_demo_data(ctx, SeedOptions(today=TODAY, documents=False, jobs=False, packages=("demofake",)))
        statuses = {m.module: (m.status, m.error) for m in report.modules}
        assert statuses["demofake.alpha.demo"] == ("ok", None)
        assert statuses["demofake.beta.demo"][0] == "failed" and "ValueError" in (
            statuses["demofake.beta.demo"][1] or ""
        )
        assert statuses["demofake.gamma.demo"] == ("skipped", "no seed_demo()")
        assert "demofake.unregistered.demo" not in statuses
        assert [m.module for m in report.modules] == [
            "demofake.alpha.demo",
            "demofake.beta.demo",
            "demofake.gamma.demo",
        ]
        with ctx.session() as session:
            names = set(session.scalars(select(Provider.name)))
        assert "Alpha Demo" in names and "Beta Demo" not in names

        out = io.StringIO()
        seed_module.print_report(report, out)
        assert "Fehler in beta: ValueError: kaputt" in out.getvalue()
    finally:
        sys.path.remove(str(root))
        for name in [m for m in sys.modules if m == "demofake" or m.startswith("demofake.")]:
            del sys.modules[name]


def test_cli_seed_demo_prints_password_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.cli import main

    monkeypatch.setenv("GA_DATA_DIR", str(tmp_path / "cli-data"))
    monkeypatch.setenv("GA_WORKER_ENABLED", "false")
    get_settings.cache_clear()
    try:
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["seed-demo", "--no-documents", "--no-jobs", "--today", "2026-12-03"])
        assert code == 0
        text = out.getvalue()
        assert text.count("Passwort:") == 1 and "Demo-Daten angelegt" in text
        out = io.StringIO()
        with redirect_stdout(out):
            assert main(["seed-demo"]) == 0
        assert "bereits angelegt" in out.getvalue() and "Passwort:" not in out.getvalue()
    finally:
        get_settings.cache_clear()


def test_demo_status_endpoint(client, app) -> None:
    assert client.get("/api/v1/demo/status").json() == {"demo": False, "seededAt": None, "label": None}
    settings = app.state.settings
    seed_module.write_marker(settings, {"demo": True, "seededAt": "2026-12-03T10:00:00+00:00"})
    data = client.get("/api/v1/demo/status").json()
    assert data["demo"] is True and data["seededAt"].startswith("2026-12-03") and "DEMO" in data["label"]


def test_manifest_matches_backend_family_and_files() -> None:
    manifest = load_manifest()
    assert manifest is not None
    family = {p["key"]: p for p in manifest["family"]}
    assert set(family) == {p.key for p in FAMILY}
    for person in FAMILY:
        assert family[person.key]["name"] == person.display_name
        assert family[person.key]["birthDate"] == person.birth_date.isoformat()
        assert family[person.key]["sex"] == person.sex_for_reference
    assert {(p["key"], p["name"], p["kind"]) for p in manifest["providers"]} == {
        (p.key, p.name, p.kind) for p in PROVIDERS
    }
    base = demo_dir()
    for entry in manifest["files"]:
        path = base / entry["file"]
        data = path.read_bytes()
        assert len(data) < 1024 * 1024, entry["file"]
        assert hashlib.sha256(data).hexdigest() == entry["sha256"], f"{entry['file']}: run demo/generate/build.py"
        assert (base / entry["golden"]).is_file()
        assert entry["person"] in family
        if entry["type"] == "document":
            assert entry["kind"] in DOCUMENT_KINDS
            assert entry["provider"] is None or entry["provider"] in {p.key for p in PROVIDERS}


def test_reset_accepts_documents_created_by_module_seeders(make_ctx, tmp_path: Path) -> None:
    """Documents a module seeder stores are recorded in the marker, so --reset still works."""
    root = tmp_path / "pkgs2"
    files = {
        "demodocs/__init__.py": "",
        "demodocs/extra/__init__.py": "",
        "demodocs/extra/plugin.py": "from app.plugins import Plugin\nplugin = Plugin(name='fake_extra')\n",
        "demodocs/extra/demo.py": """
            from app.core.documents.service import store_document
            from app.core.persons.models import Person
            from tests.helpers import make_pdf

            def seed_demo(session, persons, today):
                person = session.get(Person, persons['lina'])
                store_document(session, person, make_pdf([['Synthetischer Zusatzbefund']]), filename='zusatz.pdf',
                               kind='letter', process=False)
        """,
    }
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(content), encoding="utf-8")
    sys.path.insert(0, str(root))
    try:
        import importlib

        extra = importlib.import_module("demodocs.extra.plugin").plugin
        ctx = make_ctx(extra)
        first = seed_demo_data(ctx, SeedOptions(today=TODAY, jobs=False, packages=("demodocs",)))
        assert [m.status for m in first.modules] == ["ok"]
        marker = read_marker(ctx.settings)
        assert marker is not None and len(marker["documentHashes"]) == 11
        assert sorted(marker["personSlugs"]) == sorted(p.slug for p in FAMILY)
        ctx._db.dispose()  # type: ignore[union-attr]
        options = SeedOptions(reset=True, today=TODAY, jobs=False, packages=("demodocs",))
        again = seed_demo_data(make_ctx(extra), options)
        assert again.outcome == "seeded"
    finally:
        sys.path.remove(str(root))
        for name in [m for m in sys.modules if m == "demodocs" or m.startswith("demodocs.")]:
            del sys.modules[name]
