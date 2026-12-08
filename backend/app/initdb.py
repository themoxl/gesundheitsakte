"""Database initialisation at startup.

* If Alembic revisions exist in ``backend/migrations/versions`` -> ``alembic upgrade head`` (skipped when the
  database already is at head, which keeps test start-up fast: tests copy a migrated template database).
* Otherwise -> ``Base.metadata.create_all`` with a warning (only for a checkout without revisions).
* A database created with ``create_all`` before the first revision (no ``alembic_version`` table, but app tables)
  is stamped to head when its schema equals the models; otherwise the start stops with a clear message instead of
  failing half-way through ``CREATE TABLE``.
"""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path

from app.config import BACKEND_DIR, ConfigError
from app.db import Base, Database

log = logging.getLogger(__name__)

MIGRATIONS_DIR = BACKEND_DIR / "migrations"


def has_revisions(migrations_dir: Path = MIGRATIONS_DIR) -> bool:
    versions = migrations_dir / "versions"
    return versions.is_dir() and any(p.suffix == ".py" and not p.name.startswith("_") for p in versions.iterdir())


def _script_config():  # -> alembic.config.Config
    from alembic.config import Config

    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    config.attributes["configure_logger"] = False  # the app configured logging already
    return config


def alembic_config(db: Database):  # -> alembic.config.Config
    config = _script_config()
    config.set_main_option("sqlalchemy.url", db.url.replace("%", "%%"))
    return config


@lru_cache(maxsize=1)
def head_revision() -> str | None:
    from alembic.script import ScriptDirectory

    return ScriptDirectory.from_config(_script_config()).get_current_head()


def current_revision(db: Database) -> str | None:
    from alembic.runtime.migration import MigrationContext

    with db.engine.connect() as connection:
        return MigrationContext.configure(connection).get_current_revision()


# Not managed by Alembic: the FTS5 index (+ shadow tables, created on demand), SQLite internals, the version table
UNMANAGED_PREFIXES = ("search_fts", "sqlite_", "alembic_version")


def foreign_tables() -> set[str]:
    """Tables of models outside the app's plugins: the ignored ``_template`` module and models defined in tests
    (they may be imported in the same process). Shared by ``migrations/env.py`` and the schema comparison."""
    out: set[str] = set()
    for mapper in Base.registry.mappers:
        parts = mapper.class_.__module__.split(".")
        if parts[0] != "app" or "tests" in parts or any(p.startswith("_") for p in parts[1:]):
            out.update(table.name for table in mapper.tables)
    return out


def include_name(name: str | None, type_: str, _parent_names: object) -> bool:
    return not (type_ == "table" and name is not None and name.startswith(UNMANAGED_PREFIXES))


def make_include_object(foreign: set[str]):  # -> Callable[..., bool]
    def include_object(obj: object, name: str | None, type_: str, _reflected: bool, _compare_to: object) -> bool:
        if type_ == "table":
            return name not in foreign
        table = getattr(obj, "table", None)
        return getattr(table, "name", None) not in foreign

    return include_object


def _schema_differences(db: Database) -> list[object]:
    """Differences between the database and the models (same filters as ``migrations/env.py``)."""
    from alembic.autogenerate import compare_metadata
    from alembic.runtime.migration import MigrationContext

    opts = {
        "include_name": include_name,
        "include_object": make_include_object(foreign_tables()),
        "compare_type": True,
        "render_as_batch": True,
    }
    with db.engine.connect() as connection:
        return list(compare_metadata(MigrationContext.configure(connection, opts=opts), Base.metadata))


def _adopt_unversioned(db: Database) -> bool:
    """Stamp a pre-migration database (created by ``create_all``) when it already matches head."""
    from sqlalchemy import inspect

    tables = [t for t in inspect(db.engine).get_table_names() if not t.startswith(UNMANAGED_PREFIXES)]
    if not tables:
        return False
    differences = _schema_differences(db)
    if differences:
        raise ConfigError(
            "The data directory holds a database from before the first Alembic revision and its schema differs "
            f"from the current models ({len(differences)} differences). Create a new data directory "
            "(demo data: 'app seed-demo --reset') or migrate it by hand; it was not changed."
        )
    from alembic import command

    log.warning("Database without migration history matches the models - stamping Alembic head")
    command.stamp(alembic_config(db), "head")
    return True


def init_db(db: Database) -> None:
    """Create or upgrade the schema. All plugin models must be imported (discovery does that)."""
    if has_revisions():
        current = current_revision(db)
        if current == head_revision():
            return
        if current is None and _adopt_unversioned(db):
            return
        from alembic import command

        log.info("Running Alembic migrations (upgrade head)")
        command.upgrade(alembic_config(db), "head")
    else:
        log.warning("No Alembic revisions found - creating tables with metadata.create_all()")
        Base.metadata.create_all(db.engine)
