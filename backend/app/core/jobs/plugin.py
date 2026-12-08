from __future__ import annotations

from app.core.jobs import models
from app.core.jobs.api import router
from app.plugins import Plugin

plugin = Plugin(name="jobs", router=router, models=models, description="Background job queue + status API")
