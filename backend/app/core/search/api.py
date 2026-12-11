from __future__ import annotations

import logging

from fastapi import APIRouter, Query

from app.core.auth import AdminUser, CurrentUser, accessible_person_ids, require_person_access
from app.core.search.contract import SearchHit
from app.core.search.index import index_counts, reindex_all
from app.db import SessionDep
from app.deps import RegistryDep
from app.schemas import ApiModel, Page

router = APIRouter()
log = logging.getLogger(__name__)


class SearchStatus(ApiModel):
    fts: bool
    indexed: dict[str, int]
    providers: list[str]


class ReindexResult(ApiModel):
    documents: int
    notes: int


@router.get("", response_model=Page[SearchHit])
def search(
    user: CurrentUser,
    session: SessionDep,
    registry: RegistryDep,
    q: str = Query(min_length=2, max_length=200),
    person_id: str | None = None,
    modules: str | None = Query(None, description="Comma-separated module names (default: all)"),
    limit: int = Query(50, ge=1, le=200),
) -> Page[SearchHit]:
    """Search across all modules (FTS5 for documents and notes + every module's SearchProvider).

    Hits of persons the user cannot read are filtered out; ``total`` counts all permitted hits.
    """
    if person_id is not None:
        require_person_access(session, user, person_id)
    allowed = accessible_person_ids(session, user)
    wanted = {m.strip() for m in modules.split(",") if m.strip()} if modules else None
    hits: list[SearchHit] = []
    seen: set[tuple[str, str]] = set()
    for provider in registry.search_providers:
        if wanted is not None and provider.module not in wanted:
            continue
        try:
            found = provider.search(session, q.strip(), person_id)
        except Exception:
            log.exception("Search provider %s failed", provider.module)
            continue
        for hit in found:
            if hit.person_id is not None and allowed is not None and hit.person_id not in allowed:
                continue
            if person_id is not None and hit.person_id not in (None, person_id):
                continue
            key = (hit.type, hit.id)
            if key in seen:
                continue
            seen.add(key)
            hits.append(hit)
    hits.sort(key=lambda h: h.score, reverse=True)
    return Page(items=hits[:limit], total=len(hits))


@router.get("/status", response_model=SearchStatus)
def search_status(_admin: AdminUser, session: SessionDep, registry: RegistryDep) -> SearchStatus:
    counts = index_counts(session)
    return SearchStatus(
        fts=bool(counts) or _fts_ok(session),
        indexed=counts,
        providers=sorted({p.module for p in registry.search_providers}),
    )


def _fts_ok(session: SessionDep) -> bool:
    from app.core.search.index import ensure_fts

    return ensure_fts(session.connection())


@router.post("/reindex", response_model=ReindexResult)
def reindex(_admin: AdminUser, session: SessionDep) -> ReindexResult:
    """Rebuild the full-text index (also ``app search-reindex``)."""
    result = reindex_all(session, checkpoint=session.commit)
    session.commit()
    return ReindexResult(**result)
