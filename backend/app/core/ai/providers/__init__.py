"""Concrete AI providers. :data:`PROVIDER_CLASSES` maps ``ProviderKind`` to the implementation."""

from __future__ import annotations

from app.core.ai.providers.anthropic import AnthropicProvider
from app.core.ai.providers.base import CallRecord, HttpProvider, ModelInfo, ModelListing, PreparedCall
from app.core.ai.providers.openai_compat import AzureProvider, OpenAICompatibleProvider, OpenAIProvider

PROVIDER_CLASSES: dict[str, type[HttpProvider]] = {
    "openai_compatible": OpenAICompatibleProvider,
    "openai": OpenAIProvider,
    "anthropic": AnthropicProvider,
    "azure": AzureProvider,
}

__all__ = [
    "PROVIDER_CLASSES",
    "AnthropicProvider",
    "AzureProvider",
    "CallRecord",
    "HttpProvider",
    "ModelInfo",
    "ModelListing",
    "OpenAICompatibleProvider",
    "OpenAIProvider",
    "PreparedCall",
]
