from __future__ import annotations

from app.modules.home_assistant.api import router
from app.plugins import Plugin

plugin = Plugin(
    name="home_assistant",
    router=router,
    description="Native Home Assistant integration with person-bound, explicitly scoped tokens",
)
