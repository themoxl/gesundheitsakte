from app.modules.journal import models
from app.modules.journal.api import router
from app.modules.journal.context_api import router as context_router
from app.modules.journal.import_api import router as import_router
from app.modules.journal.providers import JournalSearch, JournalThea, JournalTimeline, journal_entity, journal_export
from app.plugins import Plugin

router.include_router(context_router)
router.include_router(import_router)

plugin = Plugin(
    name="journal",
    router=router,
    models=models,
    entity_types=[journal_entity],
    timeline_providers=[JournalTimeline()],
    thea_providers=[JournalThea()],
    search_providers=[JournalSearch()],
    export_providers=[journal_export],
    description="Health journal: recorded events, intervals, notes and document links",
)
