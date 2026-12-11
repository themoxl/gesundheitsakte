"""Registration of the episodes module (illness episodes, symptoms, administrations, fever curve)."""

from __future__ import annotations

from app.modules.episodes import models
from app.modules.episodes.api import router
from app.modules.episodes.providers import (
    EpisodeSearch,
    EpisodeSummary,
    EpisodeThea,
    EpisodeTimeline,
    administration_entity,
    episode_body,
    episode_entity,
    episodes_export,
    symptom_entity,
)
from app.plugins import Plugin

plugin = Plugin(
    name="episodes",
    router=router,
    models=models,
    entity_types=[episode_entity, symptom_entity, administration_entity],
    timeline_providers=[EpisodeTimeline()],
    body_providers=[episode_body],
    thea_providers=[EpisodeThea()],
    export_providers=[episodes_export],
    search_providers=[EpisodeSearch()],
    summary_providers=[EpisodeSummary()],
    description="Illness episodes: fever curve, symptoms, administrations (record only)",
)
