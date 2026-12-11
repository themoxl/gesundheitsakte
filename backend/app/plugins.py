"""The module contract: discovery of plugins and the registry built from them.

Every package ``app.core.<name>`` and ``app.modules.<name>`` that contains a ``plugin.py`` exporting
``plugin = Plugin(...)`` is discovered automatically. Packages whose name starts with ``_`` (for example
``app.modules._template``) are ignored. ``main.py``, ``cli.py`` and this file never need edits when a new
module is added - see docs/architecture.md.

Minimal module::

    # app/modules/labs/plugin.py
    from app.plugins import Plugin
    from . import models
    from .api import router

    plugin = Plugin(name="labs", router=router, models=models)
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import logging
import pkgutil
import re
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from types import ModuleType
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Request
from sqlalchemy.orm import Session

from app.entities import EntityType, ResolvedEntity

if TYPE_CHECKING:
    from app.config import Settings
    from app.core.body.contract import BodyMeasurementProvider, BodyProvider
    from app.core.capture.contract import CaptureSchema
    from app.core.documents.contract import TextSource
    from app.core.export.contract import ExportProvider
    from app.core.ingest.contract import IngestAdapter
    from app.core.jobs.contract import JobHandler
    from app.core.reminders.contract import ReminderProvider
    from app.core.search.contract import SearchProvider
    from app.core.summary.contract import SummaryProvider
    from app.core.thea.contract import TheaProvider
    from app.core.timeline.contract import TimelineProvider
    from app.db import Database

log = logging.getLogger(__name__)

DEFAULT_PACKAGES = ("app.core", "app.modules")
PLUGIN_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")


class PluginError(RuntimeError):
    """Invalid plugin definition or conflicting registrations."""


@dataclass
class StartupContext:
    """Passed to ``Plugin.startup`` after the database is ready (tables exist)."""

    settings: Settings
    db: Database
    registry: Registry


@dataclass
class CliContext:
    """Passed to plugin CLI commands. ``session()`` initialises the database lazily."""

    settings: Settings
    registry: Registry
    _db: Database | None = None

    @property
    def db(self) -> Database:
        if self._db is None:
            from app.db import Database
            from app.initdb import init_db

            self.settings.ensure_dirs()
            self._db = Database.for_settings(self.settings, registry=self.registry)
            init_db(self._db)
            run_startup_hooks(StartupContext(self.settings, self._db, self.registry))
        return self._db

    def session(self) -> AbstractContextManager[Session]:
        return self.db.session()


@dataclass(frozen=True)
class CliCommand:
    """A sub-command of ``app`` (e.g. ``app seed-demo``) contributed by a plugin.

    ``configure(parser)`` adds arguments; ``run(args, ctx)`` returns an exit code (``None`` = 0).
    """

    name: str
    help: str
    run: Callable[[argparse.Namespace, CliContext], int | None]
    configure: Callable[[argparse.ArgumentParser], object] | None = None


@dataclass
class Plugin:
    """Everything a core package or module contributes. All fields except ``name`` are optional."""

    name: str
    router: APIRouter | None = None  # mounted at /api/v1/<name>
    models: ModuleType | Sequence[ModuleType] | None = None  # imported for its side effect (tables)
    entity_types: Sequence[EntityType] = ()
    timeline_providers: Sequence[TimelineProvider] = ()
    body_providers: Sequence[BodyProvider] = ()
    body_measurement_providers: Sequence[BodyMeasurementProvider] = ()
    thea_providers: Sequence[TheaProvider] = ()
    capture_schemas: Sequence[CaptureSchema[Any]] = ()
    reminder_providers: Sequence[ReminderProvider] = ()
    ingest_adapters: Sequence[IngestAdapter] = ()
    export_providers: Sequence[ExportProvider] = ()
    search_providers: Sequence[SearchProvider] = ()
    summary_providers: Sequence[SummaryProvider] = ()
    job_handlers: Mapping[str, JobHandler] = field(default_factory=dict)
    text_sources: Sequence[TextSource] = ()
    cli_commands: Sequence[CliCommand] = ()
    startup: Callable[[StartupContext], None] | None = None
    description: str = ""

    def __post_init__(self) -> None:
        if not PLUGIN_NAME_RE.match(self.name):
            raise PluginError(f"invalid plugin name {self.name!r} (lowercase letters, digits, underscore)")


def discover_plugins(packages: Sequence[str] = DEFAULT_PACKAGES) -> list[Plugin]:
    """Import ``<package>.<name>.plugin`` for every non-underscore sub-package that has one."""
    found: list[Plugin] = []
    for package_name in packages:
        package = importlib.import_module(package_name)
        for info in sorted(pkgutil.iter_modules(package.__path__), key=lambda i: i.name):
            if not info.ispkg or info.name.startswith("_"):
                continue
            module_name = f"{package_name}.{info.name}.plugin"
            if importlib.util.find_spec(module_name) is None:
                continue
            module = importlib.import_module(module_name)
            plugin = getattr(module, "plugin", None)
            if not isinstance(plugin, Plugin):
                raise PluginError(f"{module_name} must export `plugin = Plugin(...)`")
            found.append(plugin)
    return found


class Registry:
    """All contributions of all plugins, validated for conflicts. Available as ``app.state.registry``,
    via the ``RegistryDep`` dependency and as ``session.info["registry"]`` (:func:`registry_of`)."""

    def __init__(self, plugins: Sequence[Plugin]) -> None:
        self.plugins: list[Plugin] = []
        self.entity_types: dict[str, EntityType] = {}
        self.job_handlers: dict[str, JobHandler] = {}
        self.capture_schemas: dict[str, CaptureSchema[Any]] = {}
        self.ingest_adapters: dict[str, IngestAdapter] = {}
        self.cli_commands: dict[str, CliCommand] = {}
        self.timeline_providers: list[TimelineProvider] = []
        self.body_providers: dict[str, BodyProvider] = {}
        self.body_measurement_providers: list[BodyMeasurementProvider] = []
        self.thea_providers: list[TheaProvider] = []
        self.reminder_providers: list[ReminderProvider] = []
        self.export_providers: list[ExportProvider] = []
        self.search_providers: list[SearchProvider] = []
        self.summary_providers: list[SummaryProvider] = []
        self.text_sources: list[TextSource] = []
        for plugin in plugins:
            self.add(plugin)

    # --- building ------------------------------------------------------------------------------
    @classmethod
    def discover(cls, extra: Sequence[Plugin] = (), packages: Sequence[str] = DEFAULT_PACKAGES) -> Registry:
        return cls([*discover_plugins(packages), *extra])

    @staticmethod
    def _unique(target: dict[str, Any], key: str, value: Any, what: str, plugin: Plugin) -> None:
        if key in target:
            raise PluginError(f"{what} {key!r} registered twice (second time by plugin {plugin.name!r})")
        target[key] = value

    def add(self, plugin: Plugin) -> None:
        if any(p.name == plugin.name for p in self.plugins):
            raise PluginError(f"plugin name {plugin.name!r} used twice")
        self.plugins.append(plugin)
        for entity_type in plugin.entity_types:
            self._unique(self.entity_types, entity_type.name, entity_type, "entity type", plugin)
        for job_type, handler in plugin.job_handlers.items():
            self._unique(self.job_handlers, job_type, handler, "job type", plugin)
        for schema in plugin.capture_schemas:
            self._unique(self.capture_schemas, schema.kind, schema, "capture schema", plugin)
        for adapter in plugin.ingest_adapters:
            self._unique(self.ingest_adapters, adapter.name, adapter, "ingest adapter", plugin)
        for command in plugin.cli_commands:
            self._unique(self.cli_commands, command.name, command, "CLI command", plugin)
        for provider in plugin.body_providers:
            self._unique(self.body_providers, provider.ref_type, provider, "body provider", plugin)
        self.timeline_providers.extend(plugin.timeline_providers)
        self.body_measurement_providers.extend(plugin.body_measurement_providers)
        self.thea_providers.extend(plugin.thea_providers)
        self.reminder_providers.extend(plugin.reminder_providers)
        self.export_providers.extend(plugin.export_providers)
        self.search_providers.extend(plugin.search_providers)
        self.summary_providers.extend(plugin.summary_providers)
        for source in plugin.text_sources:
            self.register_text_source(source)

    def register_text_source(self, source: TextSource) -> None:
        """Add a document text source (OCR, vision ...). Sources run by ascending ``priority``."""
        if any(s.name == source.name for s in self.text_sources):
            raise PluginError(f"text source {source.name!r} registered twice")
        self.text_sources.append(source)
        self.text_sources.sort(key=lambda s: s.priority)

    # --- queries -------------------------------------------------------------------------------
    def plugin(self, name: str) -> Plugin | None:
        return next((p for p in self.plugins if p.name == name), None)

    @property
    def names(self) -> list[str]:
        return [p.name for p in self.plugins]

    def thea_providers_for(self, module: str) -> list[TheaProvider]:
        return [p for p in self.thea_providers if p.module == module]

    def resolve_entity(self, session: Session, entity_type: str, entity_id: str) -> ResolvedEntity | None:
        """Resolve ``(type, id)`` via the registered :class:`EntityType`; ``None`` if unknown or missing."""
        declared = self.entity_types.get(entity_type)
        if declared is None:
            return None
        return declared.resolve_entity(session, entity_id)


def accepts_keyword(func: Callable[..., Any], name: str) -> bool:
    """True if ``func`` takes the keyword argument ``name`` (or ``**kwargs``). Lets the core pass optional,
    later-added arguments (``lang``) to providers without breaking ones written against the older signature."""
    import inspect

    try:
        parameters = inspect.signature(func).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(p.name == name or p.kind is inspect.Parameter.VAR_KEYWORD for p in parameters)


def run_startup_hooks(ctx: StartupContext) -> None:
    for plugin in ctx.registry.plugins:
        if plugin.startup is not None:
            plugin.startup(ctx)


def get_registry(request: Request) -> Registry:
    """FastAPI dependency (see ``app.deps.RegistryDep``)."""
    return request.app.state.registry


def registry_of(session: Session) -> Registry:
    """Registry of the app that created ``session`` (for services and job handlers)."""
    registry = session.info.get("registry")
    if registry is None:
        raise RuntimeError("session has no registry (create sessions via Database.for_settings(..., registry=...))")
    return registry
