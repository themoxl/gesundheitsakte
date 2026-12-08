from __future__ import annotations

from app.core.ingest.adapters import GenericObservationAdapter
from app.core.ingest.api import router
from app.plugins import Plugin

plugin = Plugin(
    name="ingest",
    router=router,
    ingest_adapters=[GenericObservationAdapter()],
    description="Token-authenticated ingest API for integrations",
)
