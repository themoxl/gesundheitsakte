"""Provider catalog ("Anbieter") - what stands behind a base URL and where an API key may go.

Einstellungen › KI offers exactly this list (``GET /api/v1/ai/presets``), modelled on the provider choice of
Provider-Oberflaeche (``ai/providers.py``): LM Studio, Ollama, own server (OpenAI-compatible), OpenAI, Azure OpenAI,
Anthropic. Each entry says openly what applies: the prefilled address, whether a key is needed and in which header
it travels, how the answer length is called in the request, where models and context windows are read, whether it
is local or leaves the machine, and how many requests run at the same time by default.

``preset`` is what the user chose; ``kind`` is the wire protocol (``openai_compatible`` | ``openai`` | ``azure`` |
``anthropic``) and selects the provider class. Several configured providers can coexist.

Parallel requests: local (LM Studio, Ollama, own server) 1 - one computer, one loaded model; two requests at once
share GPU memory and compute and each gets slower. Cloud services (OpenAI, Azure, Anthropic) compute requests side by
side; the account's rate limit decides how many work at once - 4 uses that noticeably and usually stays below the
limit of small accounts (up to 16).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit

PresetId = Literal["lmstudio", "ollama", "custom", "openai", "azure", "anthropic"]
KeyRule = Literal["none", "optional", "required"]
KeyHeader = Literal["bearer", "api-key", "x-api-key"]
Location = Literal["local", "depends", "cloud"]
Lister = Literal["lmstudio", "ollama", "openai", "anthropic", "azure"]

MAX_PARALLEL = 16
AZURE_API_VERSION = "2024-10-21"


@dataclass(frozen=True)
class Preset:
    id: PresetId
    kind: str
    label: str
    default_base_url: str | None  # None = must be entered (own server, Azure) or fixed (cloud)
    placeholder: str
    fixed_base_url: bool
    key: KeyRule
    key_header: KeyHeader
    key_env: str
    max_tokens_field: Literal["max_tokens", "max_completion_tokens"]
    location: Location
    parallel_requests: int
    listers: tuple[Lister, ...]
    reasoning: bool  # a "Denken" setting is offered (OpenAI ``reasoning_effort``)
    streaming: bool  # answers are streamed: abort after ``timeout_seconds`` without a sign of life
    api_version: bool = False  # Azure: ``api-version`` query parameter


PRESETS: tuple[Preset, ...] = (
    Preset(
        id="lmstudio",
        kind="openai_compatible",
        label="LM Studio",
        default_base_url="http://127.0.0.1:1234",
        placeholder="http://127.0.0.1:1234",
        fixed_base_url=False,
        key="none",
        key_header="bearer",
        key_env="GA_OPENAI_COMPATIBLE_API_KEY",
        max_tokens_field="max_tokens",
        location="local",
        parallel_requests=1,
        listers=("lmstudio", "openai"),
        reasoning=True,
        streaming=True,
    ),
    Preset(
        id="ollama",
        kind="openai_compatible",
        label="Ollama",
        default_base_url="http://127.0.0.1:11434",
        placeholder="http://127.0.0.1:11434",
        fixed_base_url=False,
        key="none",
        key_header="bearer",
        key_env="GA_OPENAI_COMPATIBLE_API_KEY",
        max_tokens_field="max_tokens",
        location="local",
        parallel_requests=1,
        listers=("ollama", "openai"),
        reasoning=True,
        streaming=True,
    ),
    Preset(
        id="custom",
        kind="openai_compatible",
        label="Eigener Server (OpenAI-kompatibel)",
        default_base_url=None,
        placeholder="http://mein-server:8000/v1",
        fixed_base_url=False,
        key="optional",
        key_header="bearer",
        key_env="GA_OPENAI_COMPATIBLE_API_KEY",
        max_tokens_field="max_tokens",
        location="depends",
        parallel_requests=1,
        listers=("lmstudio", "openai"),
        reasoning=True,
        streaming=True,
    ),
    Preset(
        id="openai",
        kind="openai",
        label="OpenAI",
        default_base_url="https://api.openai.com/v1",
        placeholder="https://api.openai.com/v1",
        fixed_base_url=True,
        key="required",
        key_header="bearer",
        key_env="GA_OPENAI_API_KEY",
        max_tokens_field="max_completion_tokens",
        location="cloud",
        parallel_requests=4,
        listers=("openai",),
        reasoning=True,
        streaming=False,
    ),
    Preset(
        id="azure",
        kind="azure",
        label="Azure OpenAI",
        default_base_url=None,
        placeholder="https://<ressource>.openai.azure.com",
        fixed_base_url=False,
        key="required",
        key_header="api-key",
        key_env="GA_AZURE_OPENAI_API_KEY",
        max_tokens_field="max_completion_tokens",
        location="cloud",
        parallel_requests=4,
        listers=("azure",),
        reasoning=True,
        streaming=False,
        api_version=True,
    ),
    Preset(
        id="anthropic",
        kind="anthropic",
        label="Anthropic (Claude)",
        default_base_url="https://api.anthropic.com/v1",
        placeholder="https://api.anthropic.com/v1",
        fixed_base_url=True,
        key="required",
        key_header="x-api-key",
        key_env="GA_ANTHROPIC_API_KEY",
        max_tokens_field="max_tokens",
        location="cloud",
        parallel_requests=4,
        listers=("anthropic",),
        reasoning=False,
        streaming=False,
    ),
)
BY_ID: dict[str, Preset] = {p.id: p for p in PRESETS}
KIND_DEFAULT_PRESET: dict[str, PresetId] = {"openai": "openai", "anthropic": "anthropic", "azure": "azure"}


class UnknownPresetError(ValueError):
    pass


def preset(preset_id: str | None) -> Preset:
    """The catalog entry; an unknown id fails loudly (never silently another provider)."""
    entry = BY_ID.get(preset_id or "")
    if entry is None:
        raise UnknownPresetError(f"Unknown AI provider preset {str(preset_id)[:40]!r}")
    return entry


def guess_preset(kind: str, base_url: str | None) -> PresetId:
    """Preset for a configuration from before the catalog (``kind`` + base URL only): ports 1234 and 11434 are the
    LM Studio and Ollama defaults; any other OpenAI-compatible address is an own server."""
    if kind in KIND_DEFAULT_PRESET:
        return KIND_DEFAULT_PRESET[kind]
    try:
        port = urlsplit((base_url or "").strip()).port
    except ValueError:
        port = None
    if port == 1234:
        return "lmstudio"
    if port == 11434:
        return "ollama"
    return "custom"


def default_parallel(preset_id: str) -> int:
    return BY_ID[preset_id].parallel_requests if preset_id in BY_ID else 1


def clamp_parallel(value: int | None, preset_id: str) -> int:
    if value is None:
        return default_parallel(preset_id)
    return max(1, min(MAX_PARALLEL, int(value)))
