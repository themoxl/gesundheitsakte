from __future__ import annotations

from app.core.settings import models
from app.core.settings.api import router
from app.plugins import Plugin

plugin = Plugin(name="settings", router=router, models=models, description="Server-side app and user settings")
