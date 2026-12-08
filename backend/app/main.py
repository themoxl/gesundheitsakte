"""Application factory. Never edit this file to add a module - modules are discovered (app/plugins.py)."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.routing import APIRoute

from app import __version__
from app.config import Settings, configure_logging, get_settings
from app.core.jobs.service import JobRunner, JobWorker
from app.db import Base, Database
from app.errors import ApiError, install_error_handlers
from app.frontend import mount_frontend
from app.initdb import init_db
from app.plugins import Plugin, Registry, StartupContext, run_startup_hooks
from app.schemas import ApiModel
from app.security import SecurityMiddleware

log = logging.getLogger("app")


class Health(ApiModel):
    status: str
    version: str


def _operation_id(route: APIRoute) -> str:
    tag = route.tags[0] if route.tags else "app"
    return f"{tag}_{route.name}"


def create_app(
    settings: Settings | None = None,
    *,
    extra_plugins: Sequence[Plugin] = (),
    registry: Registry | None = None,
) -> FastAPI:
    """Build the FastAPI app. ``extra_plugins`` lets tests register plugins that are not discovered."""
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    registry = registry or Registry.discover(extra=extra_plugins)
    db = Database.for_settings(settings, registry=registry)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        settings.ensure_dirs()
        app.state.secret = settings.load_secret()
        init_db(db)
        if extra_plugins:  # plugins outside discovery (tests) are not in the migrations: create what is missing
            Base.metadata.create_all(db.engine)
        runner = JobRunner(db, registry, settings)
        runner.recover_stale()
        app.state.job_runner = runner
        run_startup_hooks(StartupContext(settings=settings, db=db, registry=registry))
        worker: JobWorker | None = None
        if settings.worker_enabled:
            worker = JobWorker(runner, settings.worker_poll_seconds)
            worker.start()
        log.info("Gesundheitsakte %s ready (%d plugins)", __version__, len(registry.plugins))
        try:
            yield
        finally:
            if worker is not None:
                worker.stop()
            db.dispose()

    app = FastAPI(
        title="Gesundheitsakte",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
        generate_unique_id_function=_operation_id,
    )
    app.state.settings = settings
    app.state.db = db
    app.state.registry = registry
    install_error_handlers(app)

    @app.get("/api/v1/health", response_model=Health, tags=["health"])
    def health() -> Health:
        """Liveness check without authentication (Docker HEALTHCHECK)."""
        return Health(status="ok", version=__version__)

    for plugin in registry.plugins:
        if plugin.router is not None:
            app.include_router(plugin.router, prefix=f"/api/v1/{plugin.name}", tags=[plugin.name])

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    def api_not_found(rest: str) -> None:
        raise ApiError(404, "not_found", "Unknown API route")

    mount_frontend(app, settings.frontend_dist)
    app.add_middleware(SecurityMiddleware, settings=settings)
    return app
