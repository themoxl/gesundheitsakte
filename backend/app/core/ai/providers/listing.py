"""Model discovery per provider (Provider-Oberflaeche ``providers.read_models`` + ``capabilities.parse_models``).

Each catalog entry names its readers (``catalog.Preset.listers``); they are tried in order and the first that
reports a context window wins, otherwise the first that reports models at all. Capabilities are only what the server
says - never guessed from a model name. Embedding-only models are reported with ``type="embedding"`` and filtered
out for chat tasks by the API.

* **LM Studio** - native ``GET /api/v1/models`` (available vs. loaded, loaded context window, max window, vision,
  tool use, reasoning options, parallel slots), older ``/api/v0/models``; not loaded = JIT hint.
* **Ollama** - ``/api/tags`` (installed), ``/api/ps`` (loaded + window), ``POST /api/show`` (capabilities, window).
* **OpenAI-compatible** - ``/v1/models``; window only if the server names it (``max_model_len`` vLLM,
  ``context_length``, ``context_window``, ``meta.n_ctx`` llama.cpp). On api.openai.com non-chat families
  (embeddings, audio, images, moderation) are marked so they are not offered for chat.
* **Anthropic** - ``/v1/models``: ``max_input_tokens`` is the window, ``max_tokens`` the answer limit.
* **Azure OpenAI** - the deployments of the resource (``/openai/deployments``): deployment name + base model.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from app.core.ai.contract import ProviderError
from app.core.ai.http import request_json
from app.core.ai.providers.base import ModelInfo, ModelListing, ModelType

if TYPE_CHECKING:
    from app.core.ai.providers.base import HttpProvider

LIST_TIMEOUT = 15.0
MAX_OLLAMA_SHOW = 40
JIT_NOTE_LMSTUDIO = (
    "Nicht geladen – LM Studio lädt es beim ersten Aufruf selbst (JIT). Das dauert und kann ein anderes Modell "
    "entladen; besser vorher in LM Studio laden."
)
JIT_NOTE_OLLAMA = "Nicht geladen – Ollama lädt es beim ersten Aufruf (das dauert einen Moment)."
NO_WINDOW_NOTE = "Der Server nennt kein Kontextfenster."
AZURE_LIST_VERSIONS = ("2022-12-01", "2023-05-15")
OPENAI_NON_CHAT: tuple[tuple[str, ModelType], ...] = (
    ("text-embedding", "embedding"),
    ("embedding", "embedding"),
    ("whisper", "other"),
    ("tts", "other"),
    ("gpt-4o-mini-tts", "other"),
    ("gpt-4o-transcribe", "other"),
    ("gpt-4o-mini-transcribe", "other"),
    ("dall-e", "other"),
    ("gpt-image", "other"),
    ("omni-moderation", "other"),
    ("text-moderation", "other"),
    ("sora", "other"),
    ("babbage", "other"),
    ("davinci", "other"),
)


def positive(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


# --- LM Studio --------------------------------------------------------------------------------------
def _instance_config(entry: dict[str, Any], wanted: str) -> dict[str, Any] | None:
    """Config of the requested loaded instance or of the only one (capacities of several are never summed)."""
    instances = [i for i in entry.get("loaded_instances") or [] if isinstance(i, dict)]
    matches = [i for i in instances if i.get("id") == wanted]
    if len(matches) == 1:
        config = matches[0].get("config")
    elif wanted == entry.get("key") and len(instances) == 1:
        config = instances[0].get("config")
    else:
        return None
    return config if isinstance(config, dict) else None


def _lmstudio_model(entry: dict[str, Any], key: str, loaded: bool) -> ModelInfo:
    caps = _dict(entry.get("capabilities"))
    raw_type = str(entry.get("type") or "unknown")
    model_type: ModelType = raw_type if raw_type in ("llm", "vlm", "embedding") else "unknown"  # type: ignore[assignment]
    vision = _bool(caps.get("vision"))
    if vision is None and model_type == "vlm":
        vision = True  # the server declares a vision-language model
    reasoning_raw = caps.get("reasoning")
    options: list[str] | None = None
    default: str | None = None
    if isinstance(reasoning_raw, dict) and isinstance(reasoning_raw.get("allowed_options"), list):
        options = [str(v) for v in reasoning_raw["allowed_options"]]
        default = str(reasoning_raw["default"]) if reasoning_raw.get("default") is not None else None
    config = _instance_config(entry, key) or {}
    quant = entry.get("quantization")
    quant_name = quant.get("name") if isinstance(quant, dict) else None
    details = " · ".join(str(v) for v in (entry.get("params_string"), quant_name) if v) or None
    return ModelInfo(
        id=key,
        display_name=str(entry.get("display_name") or key),
        type=model_type,
        vision=vision,
        tools=_bool(caps.get("trained_for_tool_use")),
        thinking=bool(options and set(options) - {"off", "none"}) if options is not None else None,
        reasoning=options,
        reasoning_default=default,
        loaded=loaded,
        context_length=positive(config.get("context_length")) if loaded else None,
        max_context_length=positive(entry.get("max_context_length")),
        parallel=positive(config.get("parallel")) if loaded else None,
        details=details,
        note=None if loaded or model_type == "embedding" else JIT_NOTE_LMSTUDIO,
    )


def parse_lmstudio(data: Any) -> list[ModelInfo] | None:
    """LM Studio ``GET /api/v1/models``. The same key may be listed twice (several model folders): the loaded entry
    and the one with capabilities win. Loaded instances with their own id appear as their own entries."""
    if not isinstance(data, dict) or not isinstance(data.get("models"), list):
        return None
    found: dict[str, ModelInfo] = {}
    for entry in data["models"]:
        if not isinstance(entry, dict) or not isinstance(entry.get("key"), str) or not entry["key"]:
            continue
        key = entry["key"]
        instances = [i for i in entry.get("loaded_instances") or [] if isinstance(i, dict)]
        candidates = [_lmstudio_model(entry, key, bool(instances))]
        for instance in instances:
            instance_id = instance.get("id")
            if isinstance(instance_id, str) and instance_id and instance_id != key:
                model = _lmstudio_model({**entry, "loaded_instances": [instance]}, instance_id, True)
                model.display_name = f"{model.display_name} ({instance_id})"
                candidates.append(model)
        for candidate in candidates:
            previous = found.get(candidate.id)
            better = previous is None or (candidate.loaded and not previous.loaded)
            richer = (
                previous is not None
                and previous.reasoning is None
                and candidate.reasoning is not None
                and candidate.loaded == previous.loaded
            )
            if better or richer:
                found[candidate.id] = candidate
    return list(found.values())


def parse_lmstudio_v0(data: Any) -> list[ModelInfo] | None:
    """Older LM Studio ``GET /api/v0/models``."""
    entries = data.get("data") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return None
    if entries and not any(isinstance(e, dict) and "state" in e for e in entries):
        return None  # a plain OpenAI model list, not LM Studio's inventory
    models: list[ModelInfo] = []
    for raw in entries:
        if not isinstance(raw, dict) or not isinstance(raw.get("id"), str):
            continue
        raw_type = raw.get("type")
        loaded = raw.get("state") == "loaded"
        model_type: ModelType = (
            "embedding" if raw_type in ("embedding", "embeddings") else "vlm" if raw_type == "vlm" else "llm"
        )
        caps = _list(raw.get("capabilities"))
        models.append(
            ModelInfo(
                id=raw["id"],
                display_name=raw["id"],
                type=model_type,
                vision=True if model_type == "vlm" else None,
                tools=True if "tool_use" in caps else None,
                loaded=loaded,
                context_length=positive(raw.get("loaded_context_length")) if loaded else None,
                max_context_length=positive(raw.get("max_context_length")),
                details=raw.get("quantization") if isinstance(raw.get("quantization"), str) else None,
                note=None if loaded or model_type == "embedding" else JIT_NOTE_LMSTUDIO,
            )
        )
    return models


# --- Ollama -----------------------------------------------------------------------------------------
def parse_ollama(tags: Any, running: Any, shows: dict[str, Any] | None = None) -> list[ModelInfo] | None:
    """Ollama ``/api/tags`` + ``/api/ps`` (+ ``/api/show`` per model)."""
    listed = tags.get("models") if isinstance(tags, dict) else None
    if not isinstance(listed, list):
        return None
    active = running.get("models") if isinstance(running, dict) else None
    loaded: dict[str, dict[str, Any]] = {}
    for entry in active if isinstance(active, list) else []:
        if isinstance(entry, dict):
            for name in (entry.get("name"), entry.get("model")):
                if isinstance(name, str) and name:
                    loaded[name] = entry
    models: list[ModelInfo] = []
    for entry in listed:
        if not isinstance(entry, dict):
            continue
        name = entry.get("name") or entry.get("model")
        if not isinstance(name, str) or not name:
            continue
        run = loaded.get(name) or loaded.get(str(entry.get("model") or ""))
        show = (shows or {}).get(name)
        caps = show.get("capabilities") if isinstance(show, dict) else None
        model_type: ModelType = "unknown"
        vision = tools = thinking = None
        if isinstance(caps, list):
            vision, tools, thinking = "vision" in caps, "tools" in caps, "thinking" in caps
            if "embedding" in caps and "completion" not in caps:
                model_type = "embedding"
            elif vision:
                model_type = "vlm"
            elif "completion" in caps:
                model_type = "llm"
        max_window = None
        info = show.get("model_info") if isinstance(show, dict) else None
        if isinstance(info, dict):
            max_window = next(
                (positive(v) for k, v in info.items() if isinstance(k, str) and k.endswith(".context_length")), None
            )
        details_raw = _dict(entry.get("details"))
        details = (
            " · ".join(str(v) for v in (details_raw.get("parameter_size"), details_raw.get("quantization_level")) if v)
            or None
        )
        models.append(
            ModelInfo(
                id=name,
                display_name=name,
                type=model_type,
                vision=vision,
                tools=tools,
                thinking=thinking,
                loaded=run is not None,
                context_length=positive(run.get("context_length")) if run else None,
                max_context_length=max_window,
                details=details,
                note=None if run is not None or model_type == "embedding" else JIT_NOTE_OLLAMA,
            )
        )
    return models


# --- OpenAI-compatible, Anthropic, Azure --------------------------------------------------------------
def _openai_type(model_id: str, cloud: bool) -> ModelType:
    if not cloud:
        return "embedding" if "embed" in model_id.lower() else "unknown"
    lowered = model_id.lower()
    for prefix, kind in OPENAI_NON_CHAT:
        if lowered.startswith(prefix):
            return kind
    return "llm"


def parse_openai(data: Any, *, cloud: bool = False) -> tuple[list[ModelInfo], bool] | None:
    """``/v1/models``. Returns the models and whether any context window was reported."""
    entries = data.get("data") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return None
    models: list[ModelInfo] = []
    any_window = False
    seen: set[str] = set()
    for raw in entries:
        if not isinstance(raw, dict) or not isinstance(raw.get("id"), str) or raw["id"] in seen:
            continue
        seen.add(raw["id"])
        window = None
        for key in ("max_model_len", "context_length", "context_window"):
            window = positive(raw.get(key))
            if window:
                break
        meta = raw.get("meta")
        if window is None and isinstance(meta, dict):
            window = positive(meta.get("n_ctx")) or positive(meta.get("n_ctx_train"))
        any_window = any_window or window is not None
        models.append(
            ModelInfo(
                id=raw["id"],
                display_name=raw["id"],
                type=_openai_type(raw["id"], cloud),
                context_length=window,
            )
        )
    return models, any_window


def parse_anthropic(data: Any) -> list[ModelInfo] | None:
    entries = data.get("data") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return None
    models: list[ModelInfo] = []
    for raw in entries:
        if not isinstance(raw, dict) or not isinstance(raw.get("id"), str):
            continue
        caps = _dict(raw.get("capabilities"))
        image = caps.get("image_input")
        vision = _bool(image.get("supported")) if isinstance(image, dict) else None
        thinking_raw = caps.get("thinking")
        thinking = _bool(thinking_raw.get("supported")) if isinstance(thinking_raw, dict) else None
        models.append(
            ModelInfo(
                id=raw["id"],
                display_name=str(raw.get("display_name") or raw["id"]),
                type="llm",
                vision=True if vision is None else vision,  # every current Claude model accepts images
                thinking=thinking,
                context_length=positive(raw.get("max_input_tokens")),
                output_limit=positive(raw.get("max_tokens")),
            )
        )
    return models


def parse_azure(data: Any) -> list[ModelInfo] | None:
    """Azure ``GET /openai/deployments``: the deployment name is what requests address."""
    entries = data.get("data") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return None
    models: list[ModelInfo] = []
    for raw in entries:
        if not isinstance(raw, dict) or not isinstance(raw.get("id"), str):
            continue
        base = raw.get("model") if isinstance(raw.get("model"), str) else None
        status = raw.get("status")
        models.append(
            ModelInfo(
                id=raw["id"],
                display_name=raw["id"],
                type=_openai_type(base or raw["id"], True),
                loaded=None if status is None else status == "succeeded",
                details=base,
                note=None if status in (None, "succeeded") else f"Bereitstellung: {status}",
            )
        )
    return models


# --- readers ----------------------------------------------------------------------------------------
async def _get(provider: HttpProvider, url: str, *, retries: int = 0) -> Any:
    result = await request_json(
        "GET", url, headers=provider.headers(url), timeout=LIST_TIMEOUT, local=provider.is_local, retries=retries
    )
    return result.data


async def _post(provider: HttpProvider, url: str, body: dict[str, Any]) -> Any:
    import json

    result = await request_json(
        "POST",
        url,
        headers=provider.headers(url),
        content=json.dumps(body).encode("utf-8"),
        timeout=LIST_TIMEOUT,
        local=provider.is_local,
        retries=0,
    )
    return result.data


def _has_window(models: list[ModelInfo]) -> bool:
    return any(m.context_length or m.max_context_length for m in models)


async def read_lmstudio(provider: HttpProvider) -> ModelListing | None:
    root = provider.root_url
    try:
        parsed = parse_lmstudio(await _get(provider, f"{root}/api/v1/models"))
        if parsed is not None:
            return ModelListing(parsed, "LM Studio /api/v1/models")
    except ProviderError as exc:
        if exc.code not in ("http_404", "http_405", "invalid_response"):
            raise
    try:
        parsed = parse_lmstudio_v0(await _get(provider, f"{root}/api/v0/models"))
        if parsed is not None:
            return ModelListing(parsed, "LM Studio /api/v0/models")
    except ProviderError as exc:
        if exc.code not in ("http_404", "http_405", "invalid_response"):
            raise
    return None


async def read_ollama(provider: HttpProvider) -> ModelListing | None:
    root = provider.root_url
    try:
        tags = await _get(provider, f"{root}/api/tags")
    except ProviderError as exc:
        if exc.code in ("http_404", "http_405", "invalid_response"):
            return None
        raise
    if not isinstance(tags, dict) or not isinstance(tags.get("models"), list):
        return None
    try:
        running = await _get(provider, f"{root}/api/ps")
    except ProviderError:
        running = None
    names = [
        str(e.get("name") or e.get("model"))
        for e in tags["models"][:MAX_OLLAMA_SHOW]
        if isinstance(e, dict) and (e.get("name") or e.get("model"))
    ]
    gate = asyncio.Semaphore(4)

    async def show(name: str) -> tuple[str, Any]:
        async with gate:
            try:
                return name, await _post(provider, f"{root}/api/show", {"model": name})
            except ProviderError:
                return name, None  # older versions: capabilities stay unknown

    shows = dict(await asyncio.gather(*(show(n) for n in names)))
    parsed = parse_ollama(tags, running, shows)
    return ModelListing(parsed or [], "Ollama /api/tags, /api/ps, /api/show")


async def read_openai(provider: HttpProvider) -> ModelListing | None:
    data = await _get(provider, f"{provider.base_url}/models", retries=1)
    parsed = parse_openai(data, cloud=provider.kind == "openai")
    if parsed is None:
        raise ProviderError("invalid_response", "Der Server hat keine Modellliste geliefert.")
    models, any_window = parsed
    if any_window:
        return ModelListing(models, "/v1/models")
    for model in models:
        if model.context_length is None and provider.kind != "openai":
            model.note = model.note or NO_WINDOW_NOTE
    return ModelListing(models, None, NO_WINDOW_NOTE if provider.kind != "openai" else None)


async def read_anthropic(provider: HttpProvider) -> ModelListing | None:
    if not provider.api_key:
        raise ProviderError("no_api_key", "Für diesen Anbieter ist kein API-Schlüssel hinterlegt.")
    parsed = parse_anthropic(await _get(provider, f"{provider.base_url}/models?limit=1000", retries=1))
    if parsed is None:
        raise ProviderError("invalid_response", "Der Server hat keine Modellliste geliefert.")
    return ModelListing(parsed, "Anthropic /v1/models")


async def read_azure(provider: HttpProvider) -> ModelListing | None:
    if not provider.api_key:
        raise ProviderError("no_api_key", "Für diesen Anbieter ist kein API-Schlüssel hinterlegt.")
    last: ProviderError | None = None
    for version in AZURE_LIST_VERSIONS:
        try:
            data = await _get(provider, f"{provider.base_url}/openai/deployments?api-version={version}")
        except ProviderError as exc:
            if exc.code not in ("http_400", "http_404"):
                raise
            last = exc
            continue
        parsed = parse_azure(data)
        if parsed is not None:
            return ModelListing(parsed, "Azure /openai/deployments")
    if last is not None:
        raise ProviderError(
            "azure_no_deployments",
            "Azure nennt keine Bereitstellungen. Den Namen der Bereitstellung als Modell eintragen.",
        )
    return None


READERS: dict[str, Callable[[HttpProvider], Awaitable[ModelListing | None]]] = {
    "lmstudio": read_lmstudio,
    "ollama": read_ollama,
    "openai": read_openai,
    "anthropic": read_anthropic,
    "azure": read_azure,
}


async def read_models(provider: HttpProvider, listers: tuple[str, ...]) -> ModelListing:
    """Try the readers in order: the first listing with a context window wins, else the first with models. If none
    answers, the first error is raised (``unreachable``, ``http_401`` ... - the most telling reason)."""
    first_error: ProviderError | None = None
    without_window: ModelListing | None = None
    for name in listers:
        try:
            listing = await READERS[name](provider)
        except ProviderError as exc:
            first_error = first_error or exc
            if exc.code in ("unreachable", "local_endpoint_public", "key_target_mismatch", "no_api_key"):
                break  # another path to the same server will not help
            continue
        if listing is None:
            continue
        if _has_window(listing.models) and listing.source:
            return listing
        if without_window is None:
            without_window = listing
    if without_window is not None:
        return without_window
    if first_error is not None:
        raise first_error
    raise ProviderError("no_models", f"{provider.name} meldet keine Modelle.")
