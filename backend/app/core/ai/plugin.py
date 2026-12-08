from __future__ import annotations

from datetime import timedelta

from app.core.ai import egress, models
from app.core.ai.api import router
from app.core.ai.thea_provider import AiTheaProvider
from app.core.ai.vision_source import vision_source
from app.core.jobs.contract import JobContext
from app.core.reminders.scheduling import ensure_scheduled, prune_finished, schedule_next
from app.db import utcnow
from app.plugins import Plugin, StartupContext

PURGE_JOB = "ai.purge_previews"
PURGE_INTERVAL = timedelta(minutes=5)


def _purge_previews(ctx: JobContext) -> None:
    egress.purge_expired(ctx.session)
    prune_finished(ctx.session, PURGE_JOB, older_than=timedelta(days=1))
    schedule_next(ctx.session, PURGE_JOB, utcnow() + PURGE_INTERVAL)


def _startup(ctx: StartupContext) -> None:
    vision_source.bind(ctx.db)
    if ctx.settings.worker_enabled:
        with ctx.db.session() as session:
            egress.purge_expired(session)
            ensure_scheduled(session, PURGE_JOB, utcnow() + PURGE_INTERVAL, move_earlier=True)
            session.commit()


plugin = Plugin(
    name="ai",
    router=router,
    models=models,
    thea_providers=[AiTheaProvider()],
    text_sources=[vision_source],
    job_handlers={PURGE_JOB: _purge_previews},
    startup=_startup,
    description="AI provider layer: providers, Nur lokal, egress preview, usage log, local vision text source",
)
