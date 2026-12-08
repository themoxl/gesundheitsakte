"""API models of the AI layer (camelCase JSON). API keys are write-only: reads show ``keySet`` + ``keyHint``."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from app.core.ai.contract import AiImage, AiMessage, AiTask, AiUsage
from app.schemas import ApiModel

ConfigurableKind = Literal["openai_compatible", "anthropic", "openai", "azure"]
PresetId = Literal["lmstudio", "ollama", "custom", "openai", "azure", "anthropic"]
ReasoningMode = Literal["off", "low", "medium", "high", "on"]
CheckStep = Literal["reachable", "answer", "json", "vision"]
TaskId = Literal["thea", "extract", "vision", "images", "ocr", "chat"]
TaskWarning = Literal["no_vision", "vision_failed", "provider_disabled", "cloud_background", "local_only_blocked"]
API_VERSION_PATTERN = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}(-preview)?$"


class AiPresetInfo(ApiModel):
    """One entry of the provider catalog (Einstellungen › KI › "Anbieter")."""

    id: PresetId
    kind: ConfigurableKind
    label: str
    default_base_url: str | None
    placeholder: str
    fixed_base_url: bool
    key: Literal["none", "optional", "required"]
    key_header: Literal["bearer", "api-key", "x-api-key"]
    key_env: str
    max_tokens_field: str
    location: Literal["local", "depends", "cloud"]
    parallel_requests: int
    reasoning: bool
    streaming: bool
    api_version: bool
    default_api_version: str | None = None
    default_model: str = ""
    suggested_models: list[str] = Field(default_factory=list)


class AiCheckStepRead(ApiModel):
    step: CheckStep
    status: Literal["ok", "warn", "failed", "skipped"]
    code: str | None = None
    message: str | None = None
    detail: str | None = None
    answer: str | None = None  # the model's answer to the synthetic probe (truncated)
    duration_ms: int = 0
    input_tokens: int | None = None
    output_tokens: int | None = None
    reasoning_tokens: int | None = None


class AiCheckRead(ApiModel):
    model: str
    vision_model: str | None = None
    checked_at: datetime
    steps: dict[str, AiCheckStepRead] = Field(default_factory=dict)
    vision: bool | None = None  # measured image reading of the model that answers images
    structured: Literal["native", "prompt"] | None = None


class AiProviderRead(ApiModel):
    id: str
    name: str
    kind: str
    preset: str
    base_url: str | None
    model: str
    vision_model: str | None
    supports_vision: bool
    vision_effective: bool = False  # declared, vendor default or measured by "Modell prüfen"
    is_local: bool
    leaves_machine: bool = False  # requests go to another computer (LAN server or cloud)
    unencrypted: bool = False  # ... and without TLS
    enabled: bool
    is_default: bool
    max_tokens: int
    timeout_seconds: int
    parallel_requests: int = 1
    reasoning: ReasoningMode | None = None
    api_version: str | None = None
    key_set: bool = False
    key_source: Literal["stored", "env"] | None = None
    key_hint: str | None = None  # last 4 characters, only for stored keys
    key_env: str | None = None  # name of the environment variable that is consulted
    key_target: str | None = None  # the address a stored key is bound to (readable, default port omitted)
    key_protection: Literal["dpapi", "file"] | None = None
    last_test_at: datetime | None = None
    last_test_ok: bool | None = None
    check: AiCheckRead | None = None
    created_at: datetime
    updated_at: datetime


class AiProviderCreate(ApiModel):
    """``preset`` is the catalog entry; older clients may send only ``kind`` (the preset is derived)."""

    name: str = Field(min_length=1, max_length=120)
    preset: PresetId | None = None
    kind: ConfigurableKind | None = None
    base_url: str | None = None
    model: str = Field(min_length=1, max_length=120)
    vision_model: str | None = Field(default=None, max_length=120)
    supports_vision: bool = False
    api_key: str | None = Field(default=None, max_length=2048)
    api_key_env: str | None = Field(default=None, max_length=120, pattern=r"^[A-Z][A-Z0-9_]*$")
    enabled: bool = True
    is_default: bool = False
    max_tokens: int = Field(default=4096, ge=64, le=128000)
    timeout_seconds: int = Field(default=120, ge=5, le=900)
    parallel_requests: int | None = Field(default=None, ge=1, le=16)
    reasoning: ReasoningMode | None = None
    api_version: str | None = Field(default=None, max_length=40, pattern=API_VERSION_PATTERN)


class AiProviderUpdate(ApiModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    preset: PresetId | None = None
    base_url: str | None = None
    model: str | None = Field(default=None, min_length=1, max_length=120)
    vision_model: str | None = Field(default=None, max_length=120)
    supports_vision: bool | None = None
    api_key: str | None = Field(default=None, max_length=2048)
    clear_api_key: bool = False
    api_key_env: str | None = Field(default=None, max_length=120, pattern=r"^[A-Z][A-Z0-9_]*$")
    enabled: bool | None = None
    is_default: bool | None = None
    max_tokens: int | None = Field(default=None, ge=64, le=128000)
    timeout_seconds: int | None = Field(default=None, ge=5, le=900)
    parallel_requests: int | None = Field(default=None, ge=1, le=16)
    reasoning: ReasoningMode | None = None
    api_version: str | None = Field(default=None, max_length=40, pattern=API_VERSION_PATTERN)


class AiModelInfo(ApiModel):
    id: str
    display_name: str | None = None
    type: Literal["llm", "vlm", "embedding", "other", "unknown"] = "unknown"
    vision: bool | None = None
    tools: bool | None = None
    thinking: bool | None = None
    reasoning: list[str] | None = None
    reasoning_default: str | None = None
    loaded: bool | None = None
    context_length: int | None = None
    max_context_length: int | None = None
    output_limit: int | None = None
    parallel: int | None = None
    details: str | None = None
    note: str | None = None


class AiModelList(ApiModel):
    models: list[AiModelInfo]
    source: str | None = None  # which endpoint answered (e.g. "LM Studio /api/v1/models")
    note: str | None = None
    hidden: int = 0  # embedding-only and other non-chat models left out


class AiModelsRequest(ApiModel):
    """List models for an unsaved configuration (provider dialog). ``provider_id`` reuses a stored key - but only
    for the address it was stored for."""

    preset: PresetId | None = None
    kind: ConfigurableKind | None = None
    base_url: str | None = None
    api_key: str | None = Field(default=None, max_length=2048)
    api_version: str | None = Field(default=None, max_length=40, pattern=API_VERSION_PATTERN)
    provider_id: str | None = None


class AiTestResult(ApiModel):
    ok: bool
    code: str | None = None
    message: str | None = None
    models: list[AiModelInfo] = Field(default_factory=list)
    model_found: bool | None = None
    model_loaded: bool | None = None
    source: str | None = None
    note: str | None = None
    hidden: int = 0
    duration_ms: int = 0


class AiCheckRequest(ApiModel):
    """``model`` defaults to the configured model; ``steps`` to all of them."""

    model: str | None = Field(default=None, min_length=1, max_length=120)
    steps: list[CheckStep] | None = None


class AiCheckConfirmation(ApiModel):
    step: CheckStep
    preview_id: str
    sha256: str


class AiCheckRun(AiCheckRequest):
    confirmations: list[AiCheckConfirmation] = Field(default_factory=list)


class AiTaskProviders(ApiModel):
    thea: str | None = None
    extract: str | None = None
    vision: str | None = None
    images: str | None = None
    ocr: str | None = None
    chat: str | None = None


class AiTaskStatus(ApiModel):
    task: TaskId
    needs_vision: bool
    local_only: bool
    provider_id: str | None = None
    effective_id: str | None = None
    warning: TaskWarning | None = None


class AiSettingsRead(ApiModel):
    local_only: bool
    task_providers: AiTaskProviders
    effective: dict[str, str | None]  # task -> provider id actually used
    tasks: list[AiTaskStatus] = Field(default_factory=list)
    vision_ocr: bool = False  # scans transcribed by a local vision model during document processing


class AiSettingsUpdate(ApiModel):
    local_only: bool | None = None
    task_providers: AiTaskProviders | None = None
    vision_ocr: bool | None = None


class EgressProviderInfo(ApiModel):
    id: str | None
    name: str
    kind: str
    model: str
    is_local: bool
    host: str


class EgressMessageInfo(ApiModel):
    role: str
    text: str


class EgressImageInfo(ApiModel):
    label: str = ""
    mime: str = "image/png"
    bytes: int = 0
    sha256: str = ""
    thumbnail: str | None = None  # small JPEG data URL for the preview dialog


class AiPreviewRead(ApiModel):
    id: str
    sha256: str
    expires_at: datetime
    purpose: str
    person_id: str | None
    provider: EgressProviderInfo
    method: str
    url: str
    task: str
    bytes: int
    system: str
    messages: list[EgressMessageInfo]
    images: list[EgressImageInfo]
    schema_: dict[str, Any] | None = Field(default=None, alias="schema")
    payload_text: str
    requires_confirmation: bool


class AiCheckPreviewStep(ApiModel):
    step: CheckStep
    preview: AiPreviewRead


class AiCheckPreview(ApiModel):
    requires_confirmation: bool
    steps: list[AiCheckPreviewStep]


class AiPreviewRequest(ApiModel):
    """Generic request built in the browser (e.g. the imaging slice basket)."""

    purpose: str = Field(min_length=1, max_length=80, pattern=r"^[a-z][a-z0-9_.-]*$")
    person_id: str | None = None
    task: AiTask = "chat"
    provider_id: str | None = None
    system: str = Field(default="", max_length=20000)
    messages: list[AiMessage] = Field(min_length=1, max_length=60)
    images: list[AiImage] = Field(default_factory=list, max_length=12)
    output_schema: dict[str, Any] | None = None
    max_tokens: int | None = Field(default=None, ge=16, le=128000)


class AiRunRequest(ApiModel):
    """Either a confirmed preview (``preview_id`` + ``sha256``) or, for local providers only, a direct ``request``."""

    preview_id: str | None = None
    sha256: str | None = None
    request: AiPreviewRequest | None = None


class AiRunResult(ApiModel):
    text: str | None = None
    data: dict[str, Any] | None = None
    model: str
    usage: AiUsage
    preview_id: str | None = None


class AiUsageRead(ApiModel):
    id: str
    created_at: datetime
    provider_id: str | None
    provider_kind: str
    provider_name: str
    is_local: bool
    model: str
    operation: str
    purpose: str
    status: str
    error_code: str | None
    duration_ms: int
    bytes_out: int
    bytes_in: int
    input_tokens: int | None
    output_tokens: int | None
