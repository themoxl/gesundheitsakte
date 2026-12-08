"""Alembic environment. Imports every plugin's models via discovery so autogenerate sees all tables.

* The app runs ``alembic upgrade head`` at start (``app/initdb.py``); tests copy a migrated template database.
* New revision after a model change: ``cd backend && py -3.12 -m uv run alembic revision --autogenerate -m "..."``
  (with ``GA_DATA_DIR`` pointing to a temporary data dir that is at head), then review the file.
* ``backend/tests/test_migrations.py`` fails when the models and the migrations differ (``alembic check``).

Not managed by Alembic: the FTS5 full-text index ``search_fts`` (+ its shadow tables), created on demand by
``app/core/search/index.py``.
"""

from __future__ import annotations

from logging.config import fileConfig
from typing import Any

from alembic import context
from sqlalchemy import create_engine, pool

from app.db import Base, UTCDateTime
from app.initdb import foreign_tables, include_name, make_include_object
from app.plugins import discover_plugins

config = context.config
if config.config_file_name is not None and config.attributes.get("configure_logger", True):
    fileConfig(config.config_file_name, disable_existing_loggers=False)

discover_plugins()  # imports app.core.*/app.modules.* plugin.py -> models register on Base.metadata
target_metadata = Base.metadata

FOREIGN_TABLES = foreign_tables()  # _template and test models imported in the same process
include_object = make_include_object(FOREIGN_TABLES)


def render_item(type_: str, obj: Any, _autogen_context: Any) -> str | bool:
    """Render app column types by what they store, so revisions do not import app code."""
    if type_ == "type" and isinstance(obj, UTCDateTime):
        return "sa.DateTime()"
    return False


def _url() -> str:
    url = config.get_main_option("sqlalchemy.url")
    if url:
        return url
    from app.config import get_settings

    settings = get_settings()
    settings.ensure_dirs()
    return settings.database_url


def _configure(**kwargs: Any) -> None:
    context.configure(
        target_metadata=target_metadata,
        render_as_batch=True,
        include_name=include_name,
        include_object=include_object,
        render_item=render_item,
        compare_type=True,
        **kwargs,
    )


def run_migrations_offline() -> None:
    _configure(url=_url(), literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(_url(), poolclass=pool.NullPool, hide_parameters=True)
    with engine.connect() as connection:
        _configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
