from app.modules.trends.providers import TrendsThea
from app.plugins import Plugin

plugin = Plugin(
    name="trends", thea_providers=[TrendsThea()], description="Person-scoped longitudinal measurement context"
)
