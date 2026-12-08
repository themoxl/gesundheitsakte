"""The module's single registration point. Discovery imports ``plugin`` from here.

Contracts not used by this template (add them the same way when needed):
* ``ingest_adapters=[...]``  - see app/core/ingest/adapters.py (GenericObservationAdapter)
* ``text_sources=[...]``     - see app/core/documents/contract.py (TextSource)
* ``job_handlers={"template.rebuild": handler}`` - see app/core/jobs/contract.py
"""

from __future__ import annotations

import argparse

from app.modules._template import models
from app.modules._template.api import router
from app.modules._template.capture import TemplateCaptureSchema
from app.modules._template.providers import (
    TemplateReminders,
    TemplateSearch,
    TemplateSummary,
    TemplateThea,
    TemplateTimeline,
    entry_entity,
    template_export,
)
from app.plugins import CliCommand, CliContext, Plugin


def _count(args: argparse.Namespace, ctx: CliContext) -> int:
    from sqlalchemy import func, select

    from app.modules._template.models import TemplateEntry

    with ctx.session() as session:
        print(session.scalar(select(func.count()).select_from(TemplateEntry)))
    return 0


plugin = Plugin(
    name="template",
    router=router,
    models=models,
    entity_types=[entry_entity],
    timeline_providers=[TemplateTimeline()],
    thea_providers=[TemplateThea()],
    capture_schemas=[TemplateCaptureSchema()],
    reminder_providers=[TemplateReminders()],
    export_providers=[template_export],
    search_providers=[TemplateSearch()],
    summary_providers=[TemplateSummary()],
    cli_commands=[CliCommand(name="template-count", help="Anzahl Vorlage-Einträge", run=_count)],
    description="Template module (copy me)",
)
