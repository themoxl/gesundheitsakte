from __future__ import annotations

from app.core.thea import models
from app.core.thea.ai_statements import JOB as AI_STATEMENTS_JOB
from app.core.thea.ai_statements import statements_job
from app.core.thea.api import router
from app.core.thea.export import TheaExport
from app.core.thea.home import HomeTheaProvider
from app.plugins import Plugin

plugin = Plugin(
    name="thea",
    router=router,
    models=models,
    thea_providers=[HomeTheaProvider()],
    job_handlers={AI_STATEMENTS_JOB: statements_job},
    export_providers=[TheaExport()],
    description="Thea assistant: rule + AI statements, chat with guard, cards (docs/thea.md)",
)
