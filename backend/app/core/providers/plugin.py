from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.export.contract import ModelExportProvider
from app.core.providers import models
from app.core.providers.api import router
from app.core.providers.models import Provider
from app.core.search.contract import SearchHit
from app.entities import EntityType
from app.plugins import Plugin


class ProviderSearch:
    module = "providers"

    def search(self, session: Session, query: str, person_id: str | None) -> list[SearchHit]:
        rows = session.scalars(select(Provider).where(Provider.name.ilike(f"%{query}%")).limit(20))
        return [
            SearchHit(
                module="providers",
                type="provider",
                id=p.id,
                person_id=None,
                title=p.name,
                snippet=p.specialty,
                url="/providers",
                score=0.8,
            )
            for p in rows
        ]


plugin = Plugin(
    name="providers",
    router=router,
    models=models,
    entity_types=[
        EntityType(name="provider", model=Provider, person_attr=None, label=lambda p: p.name, url="/providers")
    ],
    export_providers=[ModelExportProvider(module="providers", models=[], global_models=[Provider])],
    search_providers=[ProviderSearch()],
    description="Doctors, clinics, labs, pharmacies",
)
