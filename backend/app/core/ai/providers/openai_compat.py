"""OpenAI chat completions format: ``openai_compatible`` (LM Studio, Ollama, own server: vLLM, llama.cpp ...),
``openai`` (cloud) and ``azure`` (Azure OpenAI).

Chat stays on the OpenAI-compatible endpoint (``/v1/chat/completions``) for every preset - it is the one that
accepts a forced JSON schema (``response_format``). Local presets stream the answer (inactivity timeout instead of a
fixed total time). A reasoning setting goes out as ``reasoning_effort`` (``off`` -> ``none``, ``on`` -> ``medium``:
the compatible vocabulary has no ``on``; models that only know on/off think with ``medium``, measured by Audit
Companion against LM Studio). A rejection of that value is a visible error, never silently dropped.
"""

from __future__ import annotations

from typing import Any, ClassVar
from urllib.parse import quote

from app.core.ai.catalog import BY_ID
from app.core.ai.contract import AiRequest, AiUsage, ProviderError, ProviderKind
from app.core.ai.jsonutil import inline_refs
from app.core.ai.providers.base import HttpProvider, ModelListing, conversation
from app.core.ai.providers.listing import read_models

COMPAT_REASONING = {"off": "none", "low": "low", "medium": "medium", "high": "high", "on": "medium"}
THINKING_TEMPERATURE = 0.6  # Provider-Oberflaeche: at temperature 0 a thinking model can loop for minutes


class OpenAICompatibleProvider(HttpProvider):
    kind: ProviderKind = "openai_compatible"
    requires_key: ClassVar[bool] = False
    default_preset: ClassVar[str] = "custom"

    def headers(self, url: str | None = None) -> dict[str, str]:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        key = self.key_for(url or self.base_url)
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return headers

    def token_field(self) -> str:
        return "max_tokens"

    def thinks(self) -> bool:
        return self.reasoning not in (None, "off")

    def build_body(self, request: AiRequest, model: str, native_schema: bool) -> tuple[str, dict[str, Any]]:
        messages: list[dict[str, Any]] = []
        system = self.system_text(request, native_schema)
        if system:
            messages.append({"role": "system", "content": system})
        turns = conversation(request)
        for index, message in enumerate(turns):
            last = index == len(turns) - 1
            if last and request.images:
                parts: list[dict[str, Any]] = []
                for image in request.images:
                    if image.label:
                        parts.append({"type": "text", "text": image.label})
                    parts.append(
                        {"type": "image_url", "image_url": {"url": f"data:{image.mime};base64,{image.data_base64}"}}
                    )
                parts.append({"type": "text", "text": message.content})
                messages.append({"role": message.role, "content": parts})
            else:
                messages.append({"role": message.role, "content": message.content})
        body: dict[str, Any] = {"model": model, "messages": messages, "stream": False}
        if self.stream:
            body["stream"] = True
            body["stream_options"] = {"include_usage": True}
        body[self.token_field()] = request.max_tokens or self.max_tokens
        if request.temperature is not None:
            body["temperature"] = request.temperature
        elif request.output_schema is not None and self.is_local:
            body["temperature"] = THINKING_TEMPERATURE if self.thinks() else 0
        if self.reasoning is not None:
            body["reasoning_effort"] = COMPAT_REASONING.get(self.reasoning, self.reasoning)
        if request.output_schema is not None and native_schema:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": request.schema_name or "result",
                    "schema": inline_refs(request.output_schema),
                    "strict": False,
                },
            }
        return "/chat/completions", body

    def parse_body(self, data: Any) -> tuple[str, AiUsage]:
        try:
            choice = data["choices"][0]
            message = choice["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError("no_text", "Das Modell hat keine Antwort geliefert. Modell-ID prüfen.") from exc
        content = message.get("content")
        if isinstance(content, list):
            content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
        if not content and message.get("refusal"):
            raise ProviderError("refusal", "Das Modell hat die Anfrage abgelehnt.")
        if not content and choice.get("finish_reason") == "length":
            raise ProviderError(
                "output_limit",
                "Die Antwortgrenze war erreicht, bevor Text kam (Denk- oder Tokenbudget aufgebraucht). "
                "„Max. Ausgabe-Tokens“ erhöhen oder den Denkmodus „Aus“ wählen.",
            )
        usage_raw = data.get("usage") or {}
        details = usage_raw.get("completion_tokens_details") if isinstance(usage_raw, dict) else None
        usage = AiUsage(
            input_tokens=usage_raw.get("prompt_tokens"),
            output_tokens=usage_raw.get("completion_tokens"),
            reasoning_tokens=details.get("reasoning_tokens") if isinstance(details, dict) else None,
        )
        return (content or "") if isinstance(content, str) else "", usage

    async def model_listing(self) -> ModelListing:
        entry = BY_ID.get(self.preset)
        listers = entry.listers if entry is not None and entry.kind == self.kind else ("lmstudio", "openai")
        return await read_models(self, listers)


class OpenAIProvider(OpenAICompatibleProvider):
    """api.openai.com (cloud, fixed base URL, ``store: false``)."""

    kind: ProviderKind = "openai"
    requires_key: ClassVar[bool] = True
    default_preset: ClassVar[str] = "openai"

    def token_field(self) -> str:
        return "max_completion_tokens"

    def build_body(self, request: AiRequest, model: str, native_schema: bool) -> tuple[str, dict[str, Any]]:
        path, body = super().build_body(request, model, native_schema)
        body["store"] = False
        return path, body


class AzureProvider(OpenAICompatibleProvider):
    """Azure OpenAI (cloud): resource endpoint + deployment (``model``) + ``api-version``; key in ``api-key``.

    With an ``api-version`` the classic deployment route is used
    (``/openai/deployments/<deployment>/chat/completions?api-version=…``); without one the v1 API
    (``/openai/v1/chat/completions`` with the deployment as ``model``)."""

    kind: ProviderKind = "azure"
    requires_key: ClassVar[bool] = True
    default_preset: ClassVar[str] = "azure"

    def headers(self, url: str | None = None) -> dict[str, str]:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        key = self.key_for(url or self.base_url)
        if key:
            headers["api-key"] = key
        return headers

    def token_field(self) -> str:
        return "max_completion_tokens"

    def build_body(self, request: AiRequest, model: str, native_schema: bool) -> tuple[str, dict[str, Any]]:
        _path, body = super().build_body(request, model, native_schema)
        if self.api_version:
            body.pop("model", None)
            deployment = quote(model, safe="")
            return f"/openai/deployments/{deployment}/chat/completions?api-version={quote(self.api_version)}", body
        return "/openai/v1/chat/completions", body
