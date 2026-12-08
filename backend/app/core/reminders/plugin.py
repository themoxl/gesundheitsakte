from __future__ import annotations

from app.core.export.contract import ModelExportProvider
from app.core.reminders import models
from app.core.reminders.api import router
from app.core.reminders.models import Reminder
from app.core.reminders.notify import digest_job
from app.core.reminders.service import DIGEST_JOB, SYNC_JOB, schedule_on_startup, sync_job
from app.core.reminders.thea import ReminderThea
from app.entities import EntityType
from app.plugins import Plugin, StartupContext


def _startup(ctx: StartupContext) -> None:
    # Periodic jobs only make sense with a running worker (tests and CLI contexts without worker skip them).
    if not ctx.settings.worker_enabled:
        return
    with ctx.db.session() as session:
        schedule_on_startup(session)


plugin = Plugin(
    name="reminders",
    router=router,
    models=models,
    entity_types=[EntityType(name="reminder", model=Reminder, label=lambda r: r.title, url="/reminders?reminder={id}")],
    # reminder_channel (Apprise URLs with secrets) is deliberately not exported
    export_providers=[ModelExportProvider(module="reminders", models=[Reminder])],
    thea_providers=[ReminderThea()],
    job_handlers={SYNC_JOB: sync_job, DIGEST_JOB: digest_job},
    startup=_startup,
    description="Reminders from modules (ReminderProvider) + manual ones; daily sync, iCal feed, Apprise digest",
)
