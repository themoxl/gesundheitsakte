"""AI layer contract (plan.md §8). Implementations (OpenAI-compatible/LM Studio, Anthropic, OpenAI) live in
``app/core/ai/providers/``. Rules that every implementation keeps:

* no redirects, fixed base URLs for cloud vendors, local endpoints only on loopback/private networks,
  response size limit, never echo upstream error pages
* real JSON schema for ``extract`` (Anthropic structured outputs, OpenAI / LM Studio ``json_schema``)
* ``is_local`` is true only for ``openai_compatible`` endpoints on loopback/LAN; everything else is cloud.
  Cloud calls need ``ensure_allowed`` + a confirmed egress preview (``app.core.ai.egress``). Calling
  ``chat``/``extract``/``vision`` of a cloud provider directly raises :class:`PreviewRequiredError` (428).
"""

from __future__ import annotations

from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, Field

from app.errors import ApiError
from app.schemas import ApiModel

ProviderKind = Literal["openai_compatible", "anthropic", "openai", "azure", "thea_service"]
AiTask = Literal["chat", "extract", "vision"]


class AiMessage(ApiModel):
    role: Literal["system", "user", "assistant"]
    content: str


class AiImage(ApiModel):
    mime: str = "image/png"
    data_base64: str
    label: str = ""  # e.g. "Seite 2" (shown in the outgoing preview)


class AiUsage(ApiModel):
    input_tokens: int | None = None
    output_tokens: int | None = None
    reasoning_tokens: int | None = None  # part of output_tokens spent on thinking (if the server reports it)


class AiChatResult(ApiModel):
    text: str
    model: str
    usage: AiUsage = Field(default_factory=AiUsage)


class AiExtractResult(ApiModel):
    data: dict[str, Any]
    model: str
    usage: AiUsage = Field(default_factory=AiUsage)
    raw_text: str | None = None


class AiRequest(ApiModel):
    """One provider-neutral request. ``images`` are attached to the last user message; ``output_schema`` makes
    it a structured extraction (JSON object matching the schema)."""

    task: AiTask = "chat"
    system: str = ""
    messages: list[AiMessage]
    images: list[AiImage] = Field(default_factory=list)
    output_schema: dict[str, Any] | None = None
    schema_name: str = "result"
    max_tokens: int | None = None
    temperature: float | None = None


@runtime_checkable
class AiProvider(Protocol):
    name: str
    kind: ProviderKind
    model: str
    is_local: bool

    async def chat(
        self, messages: list[AiMessage], *, max_tokens: int | None = None, temperature: float | None = None
    ) -> AiChatResult: ...

    async def extract(
        self, messages: list[AiMessage], schema: type[BaseModel] | dict[str, Any], *, max_tokens: int | None = None
    ) -> AiExtractResult: ...

    async def vision(
        self,
        messages: list[AiMessage],
        images: list[AiImage],
        schema: type[BaseModel] | dict[str, Any] | None = None,
        *,
        max_tokens: int | None = None,
    ) -> AiChatResult | AiExtractResult: ...


class LocalOnlyError(ApiError):
    """A cloud provider was requested while "Nur lokal" applies (HTTP 403 ``local_only``).

    Subclass of :class:`ApiError`, so raising it from an endpoint answers 403 automatically; ``scope`` and
    ``person_name`` stay available for callers that catch it.
    """

    def __init__(self, scope: Literal["global", "person"], person_name: str | None = None) -> None:
        super().__init__(
            403,
            "local_only",
            f"Local-only mode is active ({scope}); cloud AI providers are blocked",
            scope=scope,
            personName=person_name,
        )
        self.scope = scope
        self.person_name = person_name

    def __str__(self) -> str:
        return f"local-only active ({self.scope})"


class PreviewRequiredError(ApiError):
    """A cloud call without a confirmed egress preview (HTTP 428 ``preview_required``)."""

    def __init__(self, message: str = "Cloud AI calls need a confirmed egress preview") -> None:
        super().__init__(428, "preview_required", message)

    def __str__(self) -> str:
        return "preview required"


class ProviderError(Exception):
    """The AI endpoint failed. ``code`` is stable (``unreachable``, ``timeout``, ``http_401`` ...); ``message`` is a
    short German hint for the UI. Neither ever contains upstream response bodies or health data.

    ``raw_text`` is set only for ``invalid_json`` after a successful call (the model answered, but not with a JSON
    object): the model's own answer, for callers that can fall back to prose. It never goes into the message, logs
    or error responses."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int | None = None,
        retryable: bool = False,
        raw_text: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.retryable = retryable
        self.raw_text = raw_text

    def __str__(self) -> str:
        return f"{self.code}: {self.message}"
