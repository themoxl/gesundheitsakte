"""Thea backend contract - docs/thea.md §4 (binding).

Modules register ``TheaProvider`` objects via ``Plugin(thea_providers=[...])``. A provider supplies rule
based statements (no network, no AI, read-only, < 50 ms) and facts (basis for AI answers and the guard).

JSON is camelCase (``ApiModel``); TypeScript types are generated from OpenAPI.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import TYPE_CHECKING, Any, Literal, Protocol, runtime_checkable

from pydantic import Field
from sqlalchemy.orm import Session

from app.entities import ResolvedEntity
from app.schemas import ApiModel

if TYPE_CHECKING:
    from app.core.auth.models import User
    from app.core.persons.models import Person

ModuleId = str  # plugin name ("labs", "pharmacy", ...) or "home" (start page) / "timeline" / "documents"

StatementKind = Literal["fakt", "verlauf", "erklaerung", "erinnerung", "arztfrage", "pruefhinweis", "hinweis"]
StatementTone = Literal["neutral", "beachten"]
StatementOrigin = Literal["regel", "ki"]
SourceKind = Literal["observation", "document_page", "catalog_rule", "derived", "entry"]
ActionKind = Literal["zeigen", "oeffnen", "erinnerung_vorschlagen", "arztfrage_vorschlagen"]
SOURCES_REQUIRED: frozenset[str] = frozenset({"fakt", "verlauf", "erinnerung", "pruefhinweis"})
# Page text of a document the user opened explicitly (thea.md §6 "außer der Nutzer wählt ein Dokument
# ausdrücklich"): one page per fact, at most this many characters. Every other excerpt stays a short quote.
PAGE_EXCERPT_MAX_CHARS = 8000
QUOTE_EXCERPT_MAX_CHARS = 400


class TheaEntityRef(ApiModel):
    type: str
    id: str
    label: str = ""
    # frontend route; providers may leave it empty - the statements endpoint fills it from the entity registry
    url: str | None = None


class DateRange(ApiModel):
    from_: date | None = Field(default=None, alias="from")
    to: date | None = None


class TheaField(ApiModel):
    """Review queue field the user is looking at."""

    name: str
    label: str = ""
    capture_id: str | None = None


class TheaContext(ApiModel):
    """Sent by the browser (``useTheaContext``) - only identifiers and labels, never values."""

    module: ModuleId
    screen: str  # "list" | "detail" | "matrix" | "trend" | "review" | "quick-entry" | ...
    person_id: str | None = None  # None = family / start page
    entities: list[TheaEntityRef] = Field(default_factory=list)
    selection: TheaEntityRef | None = None
    range: DateRange | None = None
    field: TheaField | None = None
    view_text: str = ""


class TheaSource(ApiModel):
    id: str  # "Q1" ... per answer
    kind: SourceKind
    ref: TheaEntityRef
    locator: str | None = None  # "Seite 2", "Formel TG/HDL"
    excerpt: str | None = None  # verbatim, only from document text


class TheaFact(ApiModel):
    """Built by the server from the database, never by the browser."""

    id: str  # "Q1" ...
    label: str
    value: str
    unit: str | None = None
    at: datetime | None = None
    source: TheaSource


class TheaAction(ApiModel):
    kind: ActionKind
    label: str = ""
    target: TheaEntityRef | None = None
    payload: dict[str, Any] = Field(default_factory=dict)  # e.g. proposed reminder title/due date


class TheaStatement(ApiModel):
    id: str  # fingerprint, see statement_id()
    kind: StatementKind
    tone: StatementTone = "neutral"  # "beachten" = sober tone, no alarm colour
    text: str = Field(max_length=200)  # 1-2 sentences, Du-Form
    sources: list[TheaSource] = Field(default_factory=list)  # required for fakt/verlauf/erinnerung/pruefhinweis
    origin: StatementOrigin = "regel"
    target: TheaEntityRef | None = None
    actions: list[TheaAction] = Field(default_factory=list)
    module: ModuleId = ""


AiState = Literal["off", "queued", "running", "ready", "blocked", "error"]


class TheaAiInfo(ApiModel):
    state: AiState = "off"
    job_id: str | None = None


class TheaAiOptions(ApiModel):
    """Additive (agent B): can "Thea genauer fragen" run here, does it need the egress preview, last error."""

    available: bool = False
    requires_preview: bool = False
    error: str | None = None


class TheaStatementsResponse(ApiModel):
    statements: list[TheaStatement]
    data_version: int
    ai: TheaAiInfo = Field(default_factory=TheaAiInfo)
    ai_options: TheaAiOptions = Field(default_factory=TheaAiOptions)


@dataclass
class ResolvedTheaContext:
    """Server-side, validated context handed to providers (built by ``resolve_context``).

    ``person`` is ``None`` on family screens. ``entities``/``selection`` only contain entities that exist
    and belong to ``person`` (unknown or foreign ids are dropped). ``person_ids`` = persons the user may
    read (for family counters).
    """

    ctx: TheaContext
    user: User
    person: Person | None
    person_ids: list[str]
    entities: list[ResolvedEntity] = field(default_factory=list)
    selection: ResolvedEntity | None = None
    lang: str = "de"
    data_version: int = 0
    now: datetime | None = None

    @property
    def module(self) -> str:
        return self.ctx.module

    @property
    def person_id(self) -> str | None:
        return self.person.id if self.person is not None else None

    def entity_ids(self, entity_type: str) -> list[str]:
        return [e.id for e in self.entities if e.type == entity_type]


@runtime_checkable
class TheaProvider(Protocol):
    """Supplier of statements for one module (not the AI provider!)."""

    module: ModuleId

    def statements(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]: ...

    def facts(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaFact]: ...


def statement_id(kind: str, module: str, ids: list[str] | tuple[str, ...], data_version: int) -> str:
    """Stable fingerprint: sha256(kind, module, ids, data_version) - thea.md §4."""
    raw = json.dumps([kind, module, sorted(ids), data_version], separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()[:24]
