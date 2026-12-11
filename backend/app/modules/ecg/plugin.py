from app.modules.ecg import models
from app.modules.ecg.api import router
from app.modules.ecg.providers import EcgSearch, EcgSummary, EcgThea, EcgTimeline, ecg_body, ecg_entity, ecg_export
from app.plugins import Plugin

plugin = Plugin(
    name="ecg",
    router=router,
    models=models,
    entity_types=[ecg_entity],
    timeline_providers=[EcgTimeline()],
    body_providers=[ecg_body],
    thea_providers=[EcgThea()],
    summary_providers=[EcgSummary()],
    search_providers=[EcgSearch()],
    export_providers=[ecg_export],
    description="ECG archive, recorded measurements and original waveforms",
)
