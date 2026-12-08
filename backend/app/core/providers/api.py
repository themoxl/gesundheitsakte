from __future__ import annotations

from fastapi import APIRouter, Query, status
from sqlalchemy import func, select

from app.core.auth import AdminUser, CurrentUser
from app.core.providers.models import Provider
from app.core.providers.schemas import ProviderCreate, ProviderKind, ProviderRead, ProviderUpdate
from app.db import SessionDep
from app.errors import not_found
from app.schemas import Page

router = APIRouter()


def _get(session: SessionDep, provider_id: str) -> Provider:
    provider = session.get(Provider, provider_id)
    if provider is None:
        raise not_found("provider")
    return provider


@router.get("", response_model=Page[ProviderRead])
def list_providers(
    _user: CurrentUser,
    session: SessionDep,
    q: str | None = None,
    kind: ProviderKind | None = None,
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
) -> Page[ProviderRead]:
    query = select(Provider)
    if q:
        query = query.where(Provider.name.ilike(f"%{q}%"))
    if kind:
        query = query.where(Provider.kind == kind)
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = session.scalars(query.order_by(Provider.name).limit(limit).offset(offset))
    return Page(items=[ProviderRead.model_validate(p) for p in rows], total=total)


@router.post("", response_model=ProviderRead, status_code=status.HTTP_201_CREATED)
def create_provider(body: ProviderCreate, _user: CurrentUser, session: SessionDep) -> ProviderRead:
    provider = Provider(**body.model_dump(by_alias=False))
    session.add(provider)
    session.commit()
    return ProviderRead.model_validate(provider)


@router.get("/{provider_id}", response_model=ProviderRead)
def get_provider(provider_id: str, _user: CurrentUser, session: SessionDep) -> ProviderRead:
    return ProviderRead.model_validate(_get(session, provider_id))


@router.patch("/{provider_id}", response_model=ProviderRead)
def update_provider(provider_id: str, body: ProviderUpdate, _user: CurrentUser, session: SessionDep) -> ProviderRead:
    provider = _get(session, provider_id)
    for key, value in body.model_dump(exclude_unset=True, by_alias=False).items():
        if key in {"name", "kind"} and value is None:
            continue
        setattr(provider, key, value)
    session.commit()
    return ProviderRead.model_validate(provider)


@router.delete("/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_provider(provider_id: str, _admin: AdminUser, session: SessionDep) -> None:
    session.delete(_get(session, provider_id))
    session.commit()
