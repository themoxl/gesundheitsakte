from __future__ import annotations

from app.core.timeline.api import router
from app.core.timeline.thea import TimelineThea
from app.plugins import Plugin

plugin = Plugin(
    name="timeline",
    router=router,
    thea_providers=[TimelineThea()],
    description="Aggregated timeline of all modules (per person and family view)",
)
