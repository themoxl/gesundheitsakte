from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends

from app.core.auth import CurrentUser, token_auth
from app.core.auth.models import ApiToken
from app.core.ingest.contract import IngestResult
from app.db import SessionDep
from app.deps import RegistryDep
from app.errors import ApiError
from app.schemas import ApiModel

router = APIRouter()
log = logging.getLogger(__name__)


class IngestAdapterInfo(ApiModel):
    name: str
    description: str
    url: str


@router.get("", response_model=list[IngestAdapterInfo])
def list_adapters(_user: CurrentUser, registry: RegistryDep) -> list[IngestAdapterInfo]:
    return [
        IngestAdapterInfo(name=a.name, description=a.description, url=f"/api/v1/ingest/{a.name}")
        for a in registry.ingest_adapters.values()
    ]


@router.post("/{adapter}", response_model=IngestResult)
def ingest(
    adapter: str,
    payload: Annotated[Any, Body()],
    token: Annotated[ApiToken, Depends(token_auth("ingest"))],
    session: SessionDep,
    registry: RegistryDep,
) -> IngestResult:
    """Integration endpoint (Bearer token with scope ``ingest``). Sending the same data twice is harmless."""
    handler = registry.ingest_adapters.get(adapter)
    if handler is None:
        raise ApiError(404, "unknown_adapter", f"No ingest adapter {adapter!r}")
    result = handler.ingest(payload, token, session)
    session.commit()
    log.info(
        "Ingest %s: %d accepted, %d duplicates, %d rejected",
        adapter,
        result.accepted,
        result.duplicates,
        result.rejected,
    )
    return result
