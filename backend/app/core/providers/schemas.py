from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from app.schemas import ApiModel

ProviderKind = Literal["praxis", "klinik", "labor", "radiologie", "apotheke", "sonstige"]


class ProviderCreate(ApiModel):
    name: str = Field(min_length=1, max_length=200)
    kind: ProviderKind = "praxis"
    specialty: str | None = None
    address: str | None = None
    phone: str | None = None
    email: str | None = None
    website: str | None = None
    notes: str | None = None


class ProviderUpdate(ApiModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    kind: ProviderKind | None = None
    specialty: str | None = None
    address: str | None = None
    phone: str | None = None
    email: str | None = None
    website: str | None = None
    notes: str | None = None


class ProviderRead(ProviderCreate):
    id: str
    created_at: datetime
    updated_at: datetime
