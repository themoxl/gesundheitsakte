"""Common provider logic: prepare a vendor request (the exact outgoing body), send it, parse the answer.

``prepare`` + ``send`` are the low-level pair used by the egress preview (the stored body is sent verbatim).
``chat`` / ``extract`` / ``vision`` are the high-level :class:`~app.core.ai.contract.AiProvider` methods; they
only run for **local** providers - for cloud providers they raise ``PreviewRequiredError`` (no cloud call
without a confirmed preview, enforced on the server).

``send`` waits for a free slot of the provider (``parallel_requests``, :mod:`app.core.ai.slots`), attaches a stored
API key only to the target it was stored for (``key_target``), streams when the body asks for it (inactivity
timeout instead of a fixed total time) and never drops a requested reasoning mode silently: a rejection is an error.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, ClassVar, Literal

from pydantic import BaseModel

from app.core.ai.contract import (
    AiChatResult,
    AiExtractResult,
    AiImage,
    AiMessage,
    AiRequest,
    AiTask,
    AiUsage,
    PreviewRequiredError,
    ProviderError,
    ProviderKind,
)
from app.core.ai.http import HttpResult, request_json
from app.core.ai.jsonutil import inline_refs, parse_json_object, schema_dict, schema_instruction
from app.core.ai.netpolicy import EndpointError, server_root, target
from app.core.ai.slots import request_slot
from app.schemas import ApiModel

_THINK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)

ModelType = Literal["llm", "vlm", "embedding", "other", "unknown"]
REASONING_LABELS = {"off": "Aus", "low": "Wenig", "medium": "Mittel", "high": "Hoch", "on": "An"}


class ModelInfo(ApiModel):
    """One model as the server describes it. Unknown stays unknown (``None``) - never guessed from the name."""

    id: str
    display_name: str | None = None
    type: ModelType = "unknown"
    vision: bool | None = None
    tools: bool | None = None
    thinking: bool | None = None  # the model can think (reasoning)
    reasoning: list[str] | None = None  # reasoning options the server reports (LM Studio ``allowed_options``)
    reasoning_default: str | None = None
    loaded: bool | None = None
    context_length: int | None = None  # the window the model is loaded with (or the vendor's input limit)
    max_context_length: int | None = None
    output_limit: int | None = None
    parallel: int | None = None  # LM Studio: parallel slots of the loaded instance
    details: str | None = None  # e.g. "8B · Q4_K_M" or the Azure base model
    note: str | None = None  # e.g. JIT loading hint

    @property
    def chat_capable(self) -> bool:
        return self.type not in ("embedding", "other")


@dataclass
class ModelListing:
    """What a server says about its models. ``source`` names the endpoint that answered."""

    models: list[ModelInfo]
    source: str | None
    note: str | None = None


@dataclass
class PreparedCall:
    """The exact request that would leave the server (headers with secrets are added at send time)."""

    method: str
    url: str
    body: dict[str, Any]
    task: AiTask
    model: str
    structured: bool
    native_schema: bool
    images: list[AiImage] = field(default_factory=list)

    def body_text(self) -> str:
        return json.dumps(self.body, ensure_ascii=False, separators=(",", ":"))


@dataclass
class CallRecord:
    """Usage log entry - never contains prompts, answers or values."""

    operation: str
    model: str
    status: str  # ok | error
    error_code: str | None
    duration_ms: int
    bytes_out: int
    bytes_in: int
    usage: AiUsage


def strip_thinking(text: str) -> str:
    return _THINK.sub("", text).strip()


class HttpProvider:
    """Base class; subclasses set ``kind`` and implement the vendor hooks."""

    kind: ProviderKind
    requires_key: ClassVar[bool] = True
    default_preset: ClassVar[str] = "custom"

    def __init__(
        self,
        *,
        name: str,
        model: str,
        base_url: str,
        is_local: bool,
        api_key: str | None = None,
        config_id: str | None = None,
        vision_model: str | None = None,
        supports_vision: bool = False,
        max_tokens: int = 4096,
        timeout: float = 120.0,
        on_call: Callable[[CallRecord], None] | None = None,
        preset: str | None = None,
        reasoning: str | None = None,
        parallel_requests: int = 1,
        key_target: str | None = None,
        api_version: str | None = None,
        stream: bool = False,
    ) -> None:
        self.name = name
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.is_local = is_local
        self.api_key = api_key
        self.id = config_id
        self.vision_model = vision_model or None
        self.supports_vision = supports_vision
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.on_call = on_call
        self.preset = preset or self.default_preset
        self.reasoning = reasoning if reasoning not in (None, "", "auto") else None
        self.parallel_requests = parallel_requests
        self.key_target = key_target
        self.api_version = api_version or None
        self.stream = stream

    @property
    def root_url(self) -> str:
        """Server root (``/v1`` removed) - where LM Studio's and Ollama's native APIs live."""
        return server_root(self.base_url)

    def key_for(self, url: str) -> str | None:
        """The API key, but only for the target it was stored for. Raises when a stored key would go elsewhere."""
        if not self.api_key:
            return None
        if self.key_target is None:
            return self.api_key
        try:
            goal = target(url)
        except EndpointError:
            goal = ""
        if goal != self.key_target:
            raise ProviderError(
                "key_target_mismatch",
                "Der API-Schlüssel ist für eine andere Adresse hinterlegt und wird nicht gesendet. "
                "Unter Einstellungen › KI den Schlüssel für die neue Adresse eintragen.",
            )
        return self.api_key

    # --- vendor hooks ---------------------------------------------------------------------------
    def headers(self, url: str | None = None) -> dict[str, str]:  # pragma: no cover - abstract
        raise NotImplementedError

    def build_body(self, request: AiRequest, model: str, native_schema: bool) -> tuple[str, dict[str, Any]]:
        raise NotImplementedError  # pragma: no cover

    def parse_body(self, data: Any) -> tuple[str, AiUsage]:
        raise NotImplementedError  # pragma: no cover

    async def model_listing(self) -> ModelListing:
        raise NotImplementedError  # pragma: no cover

    async def list_models(self) -> list[ModelInfo]:
        """Models usable for chat tasks (embedding-only and other non-chat models left out)."""
        return [m for m in (await self.model_listing()).models if m.chat_capable]

    def supports_native_schema(self) -> bool:
        return True

    def native_schema_for(self, request: AiRequest) -> bool:
        """Whether this request's schema goes out as the vendor's structured output (else: in the prompt)."""
        return self.supports_native_schema()

    def truncated(self, data: Any) -> bool:
        """The answer stopped at the output limit (``max_tokens``)."""
        return False

    # --- request building -----------------------------------------------------------------------
    def model_for(self, request: AiRequest) -> str:
        if request.images and self.vision_model:
            return self.vision_model
        return self.model

    def system_text(self, request: AiRequest, native_schema: bool) -> str:
        parts = [request.system.strip()] if request.system.strip() else []
        parts.extend(m.content.strip() for m in request.messages if m.role == "system" and m.content.strip())
        if request.output_schema is not None:
            if native_schema:
                parts.append("Antworte ausschließlich mit JSON nach dem vorgegebenen Schema.")
            else:
                parts.append(schema_instruction(inline_refs(request.output_schema)))
        return "\n\n".join(parts)

    def prepare(self, request: AiRequest, *, native_schema: bool | None = None) -> PreparedCall:
        if request.images and not self.supports_vision:
            raise ProviderError("no_vision", "Das gewählte Modell kann keine Bilder lesen.")
        structured = request.output_schema is not None
        native = structured and (self.native_schema_for(request) if native_schema is None else native_schema)
        model = self.model_for(request)
        path, body = self.build_body(request, model, native)
        task: AiTask = "vision" if request.images else ("extract" if structured else "chat")
        return PreparedCall(
            method="POST",
            url=f"{self.base_url}{path}",
            body=body,
            task=task,
            model=model,
            structured=structured,
            native_schema=native,
            images=list(request.images),
        )

    # --- sending --------------------------------------------------------------------------------
    def _record(self, prepared: PreparedCall, result: HttpResult | None, bytes_out: int, error: str | None) -> None:
        if self.on_call is None:
            return
        self.on_call(
            CallRecord(
                operation=prepared.task,
                model=prepared.model,
                status="error" if error else "ok",
                error_code=error,
                duration_ms=result.duration_ms if result else 0,
                bytes_out=bytes_out,
                bytes_in=result.bytes_in if result else 0,
                usage=AiUsage(),
            )
        )

    def reasoning_error(self, exc: ProviderError, body: dict[str, Any]) -> ProviderError:
        """A rejected request that carried a reasoning mode: say so instead of retrying silently without it."""
        if exc.code not in ("http_400", "http_422") or "reasoning_effort" not in body:
            return exc
        label = REASONING_LABELS.get(self.reasoning or "", str(body.get("reasoning_effort")))
        return ProviderError(
            "reasoning_rejected",
            f"Der Server lehnt die Anfrage ab (HTTP {exc.status}). Vermutlich kennt das Modell den Denkmodus "
            f"„{label}“ nicht – unter Einstellungen › KI „Modellvorgabe“ oder eine gemeldete Stufe wählen.",
            status=exc.status,
        )

    async def send(self, prepared: PreparedCall, *, body_text: str | None = None) -> AiChatResult | AiExtractResult:
        """Send ``prepared`` (or the stored ``body_text`` verbatim). No preview check - internal use only."""
        if self.requires_key and not self.api_key:
            raise ProviderError("no_api_key", "Für diesen Anbieter ist kein API-Schlüssel hinterlegt.")
        text = body_text if body_text is not None else prepared.body_text()
        payload = text.encode("utf-8")
        body: Any = prepared.body
        if body_text is not None:
            try:
                body = json.loads(text)
            except ValueError:
                body = {}
        body = body if isinstance(body, dict) else {}
        try:
            headers = self.headers(prepared.url)
            async with request_slot(self.id, self.parallel_requests):
                result = await request_json(
                    prepared.method,
                    prepared.url,
                    headers=headers,
                    content=payload,
                    timeout=self.timeout,
                    local=self.is_local,
                    stream=body.get("stream") is True,
                )
        except ProviderError as exc:
            error = self.reasoning_error(exc, body)
            self._record(prepared, None, len(payload), error.code)
            if error is not exc:
                raise error from exc
            raise
        try:
            answer, usage = self.parse_body(result.data)
        except ProviderError as exc:
            self._record(prepared, result, len(payload), exc.code)
            raise
        answer = strip_thinking(answer)
        if self.on_call is not None:
            self.on_call(
                CallRecord(
                    operation=prepared.task,
                    model=prepared.model,
                    status="ok",
                    error_code=None,
                    duration_ms=result.duration_ms,
                    bytes_out=len(payload),
                    bytes_in=result.bytes_in,
                    usage=usage,
                )
            )
        if prepared.structured:
            if self.truncated(result.data):
                raise ProviderError(
                    "answer_truncated",
                    "Die Antwort des Modells war länger als erlaubt und wurde abgeschnitten.",
                )
            try:
                data = parse_json_object(answer)
            except ProviderError as exc:
                exc.raw_text = answer  # the call itself worked: callers may fall back to the prose answer
                raise
            return AiExtractResult(data=data, model=prepared.model, usage=usage, raw_text=answer)
        if not answer:
            raise ProviderError("no_text", "Das Modell hat keine Textantwort geliefert. Modell-ID prüfen.")
        return AiChatResult(text=answer, model=prepared.model, usage=usage)

    async def run(self, request: AiRequest) -> AiChatResult | AiExtractResult:
        """High-level call with fallbacks. Local providers only (cloud: preview + :func:`send`)."""
        if not self.is_local:
            raise PreviewRequiredError()
        prepared = self.prepare(request)
        try:
            return await self.send(prepared)
        except ProviderError as exc:
            retry_codes = ("http_400", "http_422", "reasoning_rejected")
            if not (prepared.structured and prepared.native_schema and exc.code in retry_codes):
                if prepared.structured and exc.code == "invalid_json":
                    return await self._repair_json(request)
                raise
        # the server does not understand response_format/json_schema: schema in the prompt instead
        fallback = self.prepare(request, native_schema=False)
        try:
            return await self.send(fallback)
        except ProviderError as exc:
            if exc.code == "invalid_json":
                return await self._repair_json(request)
            raise

    async def _repair_json(self, request: AiRequest) -> AiExtractResult:
        """One repair round (local only): ask again with the schema spelled out and a strict reminder."""
        repaired = request.model_copy(
            update={
                "messages": [
                    *request.messages,
                    AiMessage(
                        role="user",
                        content="Deine letzte Antwort war kein gültiges JSON. Antworte jetzt nur mit dem JSON-Objekt.",
                    ),
                ]
            }
        )
        result = await self.send(self.prepare(repaired, native_schema=False))
        assert isinstance(result, AiExtractResult)
        return result

    # --- AiProvider protocol --------------------------------------------------------------------
    async def chat(
        self, messages: list[AiMessage], *, max_tokens: int | None = None, temperature: float | None = None
    ) -> AiChatResult:
        result = await self.run(AiRequest(messages=messages, max_tokens=max_tokens, temperature=temperature))
        assert isinstance(result, AiChatResult)
        return result

    async def extract(
        self, messages: list[AiMessage], schema: type[BaseModel] | dict[str, Any], *, max_tokens: int | None = None
    ) -> AiExtractResult:
        request = AiRequest(task="extract", messages=messages, output_schema=schema_dict(schema), max_tokens=max_tokens)
        result = await self.run(request)
        assert isinstance(result, AiExtractResult)
        return result

    async def vision(
        self,
        messages: list[AiMessage],
        images: list[AiImage],
        schema: type[BaseModel] | dict[str, Any] | None = None,
        *,
        max_tokens: int | None = None,
    ) -> AiChatResult | AiExtractResult:
        request = AiRequest(
            task="vision",
            messages=messages,
            images=images,
            output_schema=schema_dict(schema) if schema is not None else None,
            max_tokens=max_tokens,
        )
        return await self.run(request)


def conversation(request: AiRequest) -> list[AiMessage]:
    """Non-system messages; guarantees the last one is from the user."""
    messages = [m for m in request.messages if m.role != "system"]
    if not messages or messages[-1].role != "user":
        raise ProviderError("invalid_request", "Die letzte Nachricht muss vom Nutzer stammen.")
    return messages
