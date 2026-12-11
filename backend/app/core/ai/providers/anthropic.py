"""Anthropic Messages API (cloud, fixed base URL ``https://api.anthropic.com/v1``).

Structured extraction uses native structured outputs (``output_config.format`` = ``json_schema``); the schema is
made strict (``additionalProperties: false``, unsupported constraints removed - pydantic validates afterwards).
A schema beyond Anthropic's complexity limits (:func:`~app.core.ai.jsonutil.strict_schema_fits`) goes into the
system text instead. A structured answer may use at least :data:`STRUCTURED_MAX_TOKENS` (a cut-off JSON is
worthless and only generated tokens are billed); answers are streamed, so a long one is not cut off by the timeout.
No sampling parameters are sent (rejected by current models), thinking blocks in the answer are ignored, a
``refusal`` stop reason becomes a :class:`ProviderError` and a structured answer that hit ``max_tokens`` becomes
``answer_truncated``.
"""

from __future__ import annotations

from typing import Any, ClassVar

from app.core.ai.contract import AiRequest, AiUsage, ProviderError, ProviderKind
from app.core.ai.jsonutil import strict_schema, strict_schema_fits
from app.core.ai.providers.base import HttpProvider, ModelListing, conversation
from app.core.ai.providers.listing import read_models

API_VERSION = "2026-10-21"
DEFAULT_MODEL = "claude-sonnet-5-5"
SUGGESTED_MODELS = ("claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5")
STRUCTURED_MAX_TOKENS = 64000  # every current Claude model allows at least this much output


class AnthropicProvider(HttpProvider):
    kind: ProviderKind = "anthropic"
    default_preset: ClassVar[str] = "anthropic"

    def headers(self, url: str | None = None) -> dict[str, str]:
        return {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "x-api-key": self.key_for(url or self.base_url) or "",
            "anthropic-version": API_VERSION,
        }

    def build_body(self, request: AiRequest, model: str, native_schema: bool) -> tuple[str, dict[str, Any]]:
        merged: list[dict[str, Any]] = []
        turns = conversation(request)
        for index, message in enumerate(turns):
            last = index == len(turns) - 1
            content: Any = message.content
            if last and request.images:
                blocks: list[dict[str, Any]] = []
                for image in request.images:
                    if image.label:
                        blocks.append({"type": "text", "text": image.label})
                    blocks.append(
                        {
                            "type": "image",
                            "source": {"type": "base64", "media_type": image.mime, "data": image.data_base64},
                        }
                    )
                blocks.append({"type": "text", "text": message.content})
                content = blocks
            if merged and merged[-1]["role"] == message.role and isinstance(content, str):
                previous = merged[-1]["content"]
                if isinstance(previous, str):
                    merged[-1]["content"] = f"{previous}\n\n{content}"
                    continue
            merged.append({"role": message.role, "content": content})
        if merged and merged[0]["role"] != "user":
            merged.insert(0, {"role": "user", "content": "(Gesprächsbeginn)"})
        max_tokens = request.max_tokens or self.max_tokens
        if request.output_schema is not None and request.max_tokens is None:
            max_tokens = max(max_tokens, STRUCTURED_MAX_TOKENS)
        body: dict[str, Any] = {"model": model, "max_tokens": max_tokens}
        if self.stream:
            body["stream"] = True
        system = self.system_text(request, native_schema)
        if system:
            body["system"] = system
        body["messages"] = merged
        if request.output_schema is not None and native_schema:
            body["output_config"] = {"format": {"type": "json_schema", "schema": strict_schema(request.output_schema)}}
        return "/messages", body

    def native_schema_for(self, request: AiRequest) -> bool:
        return request.output_schema is not None and strict_schema_fits(strict_schema(request.output_schema))

    def truncated(self, data: Any) -> bool:
        return isinstance(data, dict) and data.get("stop_reason") in ("max_tokens", "model_context_window_exceeded")

    def parse_body(self, data: Any) -> tuple[str, AiUsage]:
        if not isinstance(data, dict):
            raise ProviderError("no_text", "Das Modell hat keine Antwort geliefert.")
        if data.get("stop_reason") == "refusal":
            raise ProviderError("refusal", "Das Modell hat die Anfrage abgelehnt.")
        blocks = data.get("content")
        if not isinstance(blocks, list):
            raise ProviderError("no_text", "Das Modell hat keine Antwort geliefert.")
        text = "".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")
        usage_raw = data.get("usage") or {}
        usage = AiUsage(input_tokens=usage_raw.get("input_tokens"), output_tokens=usage_raw.get("output_tokens"))
        return text, usage

    async def model_listing(self) -> ModelListing:
        return await read_models(self, ("anthropic",))
