from __future__ import annotations

from app.core.summary.api import router
from app.plugins import Plugin

plugin = Plugin(
    name="summary",
    router=router,
    description="Person summaries (emergency, doctor visit) aggregated from SummaryProviders",
)
