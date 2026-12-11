"""API models of the Thea endpoints beyond the binding contract (``contract.py``)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from app.core.ai.schemas import AiPreviewRead
from app.core.thea.contract import TheaContext, TheaSource
from app.schemas import ApiModel

CardKind = Literal["arztfrage", "erinnerung"]
CardStatus = Literal["offen", "uebernommen", "verworfen", "veraltet"]


class TheaSettingsRead(ApiModel):
    enabled: bool
    modules: dict[str, bool]
    proactive_ai: bool
    ai_statements: bool


class TheaSettingsUpdate(ApiModel):
    enabled: bool | None = None
    modules: dict[str, bool] | None = None
    proactive_ai: bool | None = None
    ai_statements: bool | None = None


class TheaAskRequest(ApiModel):
    context: TheaContext
    message: str = Field(min_length=1, max_length=4000)
    thread_id: str | None = None


class TheaAskBody(TheaAskRequest):
    preview_id: str | None = None
    preview_sha256: str | None = None


class TheaAskPreview(ApiModel):
    preview: AiPreviewRead
    thread_id: str


class TheaAiStatementsRequest(ApiModel):
    context: TheaContext
    preview_id: str | None = None
    preview_sha256: str | None = None


class TheaAiStatementsPreview(ApiModel):
    preview: AiPreviewRead


class TheaCardRead(ApiModel):
    id: str
    person_id: str = Field(validation_alias="subject_person_id")
    thread_id: str | None
    kind: str
    title: str
    details: str | None
    due_at: datetime | None
    status: str
    statement_id: str | None
    result_type: str | None
    result_id: str | None
    target_type: str | None = None
    target_id: str | None = None
    target_label: str | None = None
    target_url: str | None = None
    created_at: datetime
    updated_at: datetime


class TheaCardCreate(ApiModel):
    kind: CardKind
    person_id: str
    title: str = Field(min_length=1, max_length=300)
    details: str | None = Field(default=None, max_length=4000)
    due_at: datetime | None = None
    statement_id: str | None = None
    thread_id: str | None = None


class TheaCardDecision(ApiModel):
    """``person_id`` = the person active in the UI; a card of another person is stale (``409 card_stale``)."""

    person_id: str | None = None


class TheaThreadRead(ApiModel):
    id: str
    person_id: str | None = Field(validation_alias="subject_person_id")
    title: str
    archived: bool
    created_at: datetime
    updated_at: datetime
    message_count: int = 0


class TheaMessageRead(ApiModel):
    id: str
    role: str
    text: str
    status: str
    sources: list[TheaSource] = Field(default_factory=list, validation_alias="sources_json")
    warnings: list[str] = Field(default_factory=list, validation_alias="warnings_json")
    card: TheaCardRead | None = None
    model: str | None = None
    error_code: str | None = None
    created_at: datetime


class TheaThreadDetail(ApiModel):
    thread: TheaThreadRead
    messages: list[TheaMessageRead]


class TheaThreadCreate(ApiModel):
    person_id: str | None = None
