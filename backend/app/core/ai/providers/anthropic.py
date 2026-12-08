"""Anthropic Messages API (cloud, fixed base URL ``https://api.anthropic.com/v1``).

Structured extraction uses native structured outputs (``output_config.format`` = ``json_schema``); the schema is
made strict (``additionalProperties: false``, unsupported constraints removed - pydantic validates afterwards).
No sampling parameters are sent (rejected by current models), thinking blocks in the answer are ignored and a
``refusal`` stop reason becomes a :class:`ProviderError`.
"""

from __future__ import annotations

from typing import Any, ClassVar

from app.core.ai.contract import AiRequest, AiUsage, ProviderError, ProviderKind
from app.core.ai.jsonutil import strict_schema
from app.core.ai.providers.base import HttpProvider, ModelListing, conversation
from app.core.ai.providers.listing import read_models

API_VERSION = "2026-10-21"
DEFAULT_MODEL = "claude-sonnet-5-5"
SUGGESTED_MODELS = ("claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5")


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
        body: dict[str, Any] = {"model": model, "max_tokens": request.max_tokens or self.max_tokens}
        system = self.system_text(request, native_schema)
        if system:
            body["system"] = system
        body["messages"] = merged
        if request.output_schema is not None and native_schema:
            body["output_config"] = {"format": {"type": "json_schema", "schema": strict_schema(request.output_schema)}}
        return "/messages", body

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
