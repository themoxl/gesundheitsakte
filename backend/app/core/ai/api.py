"""AI endpoints (``/api/v1/ai``): status, provider catalog, provider CRUD (admins), connection test, model lists with
capabilities, "Modell prüfen", task defaults, "Nur lokal", generic egress preview + run, usage log. Endpoints are
sync; async provider calls run via ``asyncio.run`` in the request's worker thread."""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import Coroutine
from typing import Any, Literal, TypeVar

from fastapi import APIRouter, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.ai import check, egress
from app.core.ai.catalog import AZURE_API_VERSION, PRESETS, Preset, UnknownPresetError, clamp_parallel, guess_preset
from app.core.ai.catalog import preset as catalog_preset
from app.core.ai.contract import AiChatResult, AiRequest, PreviewRequiredError, ProviderError
from app.core.ai.keystore import (
    SecretError,
    encrypt_secret,
    env_var_for,
    key_hint,
    key_protection,
    resolve_api_key,
    validate_api_key,
)
from app.core.ai.models import AiEgress, AiProviderConfig, AiUsageLog
from app.core.ai.netpolicy import (
    EndpointError,
    base_url_for,
    classify,
    leaves_machine,
    normalize_for_preset,
    readable_target,
    safe_target,
    unencrypted,
)
from app.core.ai.providers import PROVIDER_CLASSES, HttpProvider, ModelListing
from app.core.ai.providers.anthropic import DEFAULT_MODEL as ANTHROPIC_DEFAULT
from app.core.ai.providers.anthropic import SUGGESTED_MODELS as ANTHROPIC_MODELS
from app.core.ai.schemas import (
    AiCheckPreview,
    AiCheckPreviewStep,
    AiCheckRead,
    AiCheckRequest,
    AiCheckRun,
    AiModelInfo,
    AiModelList,
    AiModelsRequest,
    AiPresetInfo,
    AiPreviewRead,
    AiPreviewRequest,
    AiProviderCreate,
    AiProviderRead,
    AiProviderUpdate,
    AiRunRequest,
    AiRunResult,
    AiSettingsRead,
    AiSettingsUpdate,
    AiTaskProviders,
    AiTaskStatus,
    AiTestResult,
    AiUsageRead,
)
from app.core.ai.service import (
    TASK_SETTING,
    TASKS,
    build_provider,
    config_for,
    config_supports_vision,
    ensure_allowed,
    get_provider,
    global_local_only,
    task_providers,
    task_statuses,
)
from app.core.auth import AdminUser, CurrentUser, require_person_access
from app.core.settings.service import get_setting, set_setting
from app.db import SessionDep, utcnow
from app.errors import ApiError, bad_request, not_found
from app.schemas import ApiModel, OkResponse, Page

router = APIRouter()
T = TypeVar("T")


def run_async(coro: Coroutine[Any, Any, T]) -> T:
    """Run a provider coroutine from a sync endpoint/job (worker thread without a running loop)."""
    return asyncio.run(coro)


def provider_error(exc: ProviderError) -> ApiError:
    return ApiError(502, "ai_provider_error", exc.message, providerCode=exc.code)


# --- status ------------------------------------------------------------------------------------
class AiStatus(ApiModel):
    enabled: bool
    state: Literal["aus", "lokal", "cloud"]
    provider: str | None = None
    model: str | None = None
    local_only: bool
    providers: int = 0


@router.get("/status", response_model=AiStatus)
def ai_status(_user: CurrentUser, session: SessionDep) -> AiStatus:
    provider = get_provider(session)
    count = session.scalar(select(func.count()).select_from(AiProviderConfig)) or 0
    if provider is None:
        return AiStatus(enabled=False, state="aus", local_only=global_local_only(session), providers=count)
    return AiStatus(
        enabled=True,
        state="lokal" if provider.is_local else "cloud",
        provider=provider.name,
        model=provider.model,
        local_only=global_local_only(session),
        providers=count,
    )


def preset_info(entry: Preset) -> AiPresetInfo:
    return AiPresetInfo(
        id=entry.id,
        kind=entry.kind,  # type: ignore[arg-type]
        label=entry.label,
        default_base_url=entry.default_base_url,
        placeholder=entry.placeholder,
        fixed_base_url=entry.fixed_base_url,
        key=entry.key,
        key_header=entry.key_header,
        key_env=entry.key_env,
        max_tokens_field=entry.max_tokens_field,
        location=entry.location,
        parallel_requests=entry.parallel_requests,
        reasoning=entry.reasoning,
        streaming=entry.streaming,
        api_version=entry.api_version,
        default_api_version=AZURE_API_VERSION if entry.api_version else None,
        default_model=ANTHROPIC_DEFAULT if entry.id == "anthropic" else "",
        suggested_models=list(ANTHROPIC_MODELS) if entry.id == "anthropic" else [],
    )


@router.get("/presets", response_model=list[AiPresetInfo])
def provider_presets(_user: CurrentUser) -> list[AiPresetInfo]:
    """The provider catalog shown under Einstellungen › KI (Provider-Oberflaeche's provider choice)."""
    return [preset_info(entry) for entry in PRESETS]


# --- providers ---------------------------------------------------------------------------------
def request_url(config: AiProviderConfig) -> str:
    return base_url_for(config.kind, config.base_url, config.preset)


def check_read(config: AiProviderConfig) -> AiCheckRead | None:
    if not isinstance(config.check_json, dict):
        return None
    try:
        return AiCheckRead.model_validate(config.check_json)
    except ValueError:
        return None


def provider_read(session: Session, config: AiProviderConfig) -> AiProviderRead:
    key, source = resolve_api_key(session, config)
    data = AiProviderRead.model_validate(config)
    data.key_set = bool(key)
    data.key_source = source
    data.key_hint = config.api_key_hint if source == "stored" else None
    data.key_env = env_var_for(config)
    data.key_target = readable_target(config.key_target) if source == "stored" else None
    data.key_protection = key_protection(session) if source == "stored" else None
    data.vision_effective = config_supports_vision(config)
    data.parallel_requests = clamp_parallel(config.parallel_requests, config.preset)
    data.check = check_read(config)
    try:
        url = request_url(config)
    except EndpointError:
        url = ""
    data.leaves_machine = leaves_machine(url)
    data.unencrypted = unencrypted(url)
    return data


def _get_config(session: Session, provider_id: str) -> AiProviderConfig:
    config = session.get(AiProviderConfig, provider_id)
    if config is None:
        raise not_found("AI provider")
    return config


def _resolve_preset(preset_id: str | None, kind: str | None, base_url: str | None) -> Preset:
    if preset_id is None and kind is None:
        raise bad_request("preset_required", "Choose a provider (preset)")
    try:
        entry = catalog_preset(preset_id or guess_preset(kind or "", base_url))
    except UnknownPresetError as exc:
        raise bad_request("unknown_preset", str(exc)) from exc
    if kind is not None and entry.kind != kind:
        raise bad_request("preset_kind_mismatch", "Preset and kind do not match")
    return entry


def _apply_endpoint(config: AiProviderConfig, base_url: str | None) -> None:
    """Normalize the entered address for the preset (or keep the stored one) and derive ``is_local``."""
    entry = catalog_preset(config.preset)
    if entry.fixed_base_url:
        config.base_url = None
    else:
        raw = (base_url or "").strip() or config.base_url or entry.default_base_url
        if not raw:
            raise bad_request("base_url_required", f"{entry.label} needs an address, e.g. {entry.placeholder}")
        try:
            config.base_url = normalize_for_preset(entry.id, raw)
        except EndpointError as exc:
            raise bad_request("invalid_base_url", str(exc)) from exc
    config.is_local = classify(config.kind, config.base_url, config.preset)


def _apply_key(session: Session, config: AiProviderConfig, api_key: str | None) -> None:
    if api_key is None or not api_key.strip():
        return
    try:
        value = validate_api_key(api_key)
    except SecretError as exc:
        raise bad_request("invalid_api_key", str(exc)) from exc
    config.api_key_encrypted = encrypt_secret(session, value)
    config.api_key_hint = key_hint(value)
    config.key_target = safe_target(request_url(config))


def _clear_key(config: AiProviderConfig) -> None:
    config.api_key_encrypted, config.api_key_hint, config.key_target = None, None, None


def _single_default(session: Session, config: AiProviderConfig) -> None:
    if config.is_default:
        for other in session.scalars(select(AiProviderConfig).where(AiProviderConfig.id != config.id)):
            other.is_default = False


def _api_version(entry: Preset, value: str | None) -> str | None:
    if not entry.api_version:
        return None
    return value or None


@router.get("/providers", response_model=list[AiProviderRead])
def list_providers(_user: CurrentUser, session: SessionDep) -> list[AiProviderRead]:
    rows = session.scalars(select(AiProviderConfig).order_by(AiProviderConfig.created_at))
    return [provider_read(session, c) for c in rows]


@router.post("/providers", response_model=AiProviderRead, status_code=status.HTTP_201_CREATED)
def create_provider(body: AiProviderCreate, _admin: AdminUser, session: SessionDep) -> AiProviderRead:
    entry = _resolve_preset(body.preset, body.kind, body.base_url)
    config = AiProviderConfig(
        name=body.name.strip(),
        kind=entry.kind,
        preset=entry.id,
        model=body.model.strip(),
        vision_model=(body.vision_model or "").strip() or None,
        supports_vision=body.supports_vision,
        api_key_env=body.api_key_env,
        enabled=body.enabled,
        is_default=body.is_default,
        max_tokens=body.max_tokens,
        timeout_seconds=body.timeout_seconds,
        parallel_requests=clamp_parallel(body.parallel_requests, entry.id),
        reasoning=body.reasoning if entry.reasoning else None,
        api_version=_api_version(entry, body.api_version),
    )
    _apply_endpoint(config, body.base_url)
    _apply_key(session, config, body.api_key)
    session.add(config)
    session.flush()
    _single_default(session, config)
    session.commit()
    return provider_read(session, config)


@router.patch("/providers/{provider_id}", response_model=AiProviderRead)
def update_provider(provider_id: str, body: AiProviderUpdate, _admin: AdminUser, session: SessionDep) -> AiProviderRead:
    config = _get_config(session, provider_id)
    changes = body.model_dump(exclude_unset=True, by_alias=False)
    old_target = config.key_target
    endpoint_changed = False
    if changes.get("preset") and changes["preset"] != config.preset:
        entry = _resolve_preset(changes["preset"], None, None)
        if entry.kind != config.kind:
            raise bad_request("preset_kind_change", "A provider can only switch to a preset of the same protocol")
        config.preset = entry.id
        endpoint_changed = True
    entry = catalog_preset(config.preset)
    for key in ("name", "model"):
        if changes.get(key):
            setattr(config, key, str(changes[key]).strip())
    if "vision_model" in changes:
        config.vision_model = (changes["vision_model"] or "").strip() or None
    for key in ("supports_vision", "enabled", "is_default", "max_tokens", "timeout_seconds"):
        if changes.get(key) is not None:
            setattr(config, key, changes[key])
    if "parallel_requests" in changes:
        config.parallel_requests = clamp_parallel(changes["parallel_requests"], config.preset)
    if "reasoning" in changes:
        config.reasoning = changes["reasoning"] if entry.reasoning else None
    if "api_version" in changes:
        config.api_version = _api_version(entry, changes["api_version"])
    if "api_key_env" in changes:
        config.api_key_env = changes["api_key_env"] or None
    if "base_url" in changes or endpoint_changed:
        _apply_endpoint(config, changes.get("base_url"))
    if body.clear_api_key:
        _clear_key(config)
    elif config.api_key_encrypted and old_target and safe_target(request_url(config)) != old_target:
        _clear_key(config)  # a stored key never follows the provider to another address
    _apply_key(session, config, body.api_key)
    _single_default(session, config)
    session.commit()
    return provider_read(session, config)


@router.delete("/providers/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_provider(provider_id: str, _admin: AdminUser, session: SessionDep) -> None:
    config = _get_config(session, provider_id)
    mapping = {k: v for k, v in task_providers(session).items() if v and v != provider_id}
    set_setting(session, TASK_SETTING, mapping or None)
    session.delete(config)
    session.commit()


def _model_list(listing: ModelListing) -> AiModelList:
    chat = [m for m in listing.models if m.chat_capable]
    return AiModelList(
        models=[AiModelInfo.model_validate(m) for m in chat],
        source=listing.source,
        note=listing.note,
        hidden=len(listing.models) - len(chat),
    )


@router.post("/providers/{provider_id}/test", response_model=AiTestResult)
def test_provider(provider_id: str, _admin: AdminUser, session: SessionDep) -> AiTestResult:
    """Connection test = model listing (sends no content, so no preview is needed)."""
    config = _get_config(session, provider_id)
    provider = build_provider(session, config, purpose="test", log_usage=False)
    started = time.monotonic()
    try:
        listing = _model_list(run_async(provider.model_listing()))
    except ProviderError as exc:
        config.last_test_at, config.last_test_ok = utcnow(), False
        session.commit()
        return AiTestResult(ok=False, code=exc.code, message=exc.message)
    config.last_test_at, config.last_test_ok = utcnow(), True
    session.commit()
    found = next((m for m in listing.models if m.id == config.model), None)
    return AiTestResult(
        ok=True,
        models=listing.models,
        model_found=(found is not None) if listing.models else None,
        model_loaded=found.loaded if found is not None else None,
        source=listing.source,
        note=listing.note,
        hidden=listing.hidden,
        duration_ms=int((time.monotonic() - started) * 1000),
    )


@router.get("/providers/{provider_id}/models", response_model=AiModelList)
def provider_models(provider_id: str, _admin: AdminUser, session: SessionDep) -> AiModelList:
    config = _get_config(session, provider_id)
    try:
        return _model_list(run_async(build_provider(session, config, log_usage=False).model_listing()))
    except ProviderError as exc:
        raise provider_error(exc) from exc


def _probe_key(
    session: Session, body: AiModelsRequest, entry: Preset, stored: AiProviderConfig | None, url: str
) -> tuple[str | None, str | None]:
    """``(key, bound target)`` for an unsaved configuration. A stored key is reused only for its own target."""
    if body.api_key and body.api_key.strip():
        try:
            return validate_api_key(body.api_key), None
        except SecretError as exc:
            raise bad_request("invalid_api_key", str(exc)) from exc
    goal = safe_target(url)
    if stored is not None:
        key, source = resolve_api_key(session, stored)
        if key and source == "stored" and stored.key_target and stored.key_target == goal:
            return key, stored.key_target
        if key and source == "env" and safe_target(request_url(stored)) == goal:
            return key, None
        return None, None
    value = os.environ.get(entry.key_env, "").strip()
    return value or None, None


@router.post("/models", response_model=AiModelList)
def models_for(body: AiModelsRequest, _admin: AdminUser, session: SessionDep) -> AiModelList:
    """Model list for a configuration that is not saved yet (provider dialog)."""
    entry = _resolve_preset(body.preset, body.kind, body.base_url)
    stored = session.get(AiProviderConfig, body.provider_id) if body.provider_id else None
    probe = AiProviderConfig(name="probe", kind=entry.kind, preset=entry.id, model="-")
    _apply_endpoint(probe, body.base_url)
    url = request_url(probe)
    key, bound = _probe_key(session, body, entry, stored, url)
    provider = PROVIDER_CLASSES[entry.kind](
        name=entry.label,
        model="-",
        base_url=url,
        is_local=probe.is_local,
        api_key=key,
        preset=entry.id,
        key_target=bound,
        api_version=_api_version(entry, body.api_version),
    )
    try:
        return _model_list(run_async(provider.model_listing()))
    except ProviderError as exc:
        raise provider_error(exc) from exc


# --- model check ("Modell prüfen") ---------------------------------------------------------------
def _check_context(config: AiProviderConfig, step: str, model: str) -> dict[str, Any]:
    return {"providerId": config.id, "step": step, "model": model}


@router.post("/providers/{provider_id}/check/preview", response_model=AiCheckPreview)
def check_preview(provider_id: str, body: AiCheckRequest, admin: AdminUser, session: SessionDep) -> AiCheckPreview:
    """Egress previews of the synthetic probes (cloud providers need them confirmed before "Modell prüfen")."""
    config = _get_config(session, provider_id)
    model = body.model or config.model
    steps: list[check.Step] = [s for s in (body.steps or check.CONTENT_STEPS) if s in check.CONTENT_STEPS]
    out: list[AiCheckPreviewStep] = []
    for step in steps:
        provider = check.probe_provider(build_provider(session, config, purpose=check.PURPOSE), model, step)
        ensure_allowed(session, provider, None)
        try:
            row = egress.create_preview(
                session,
                provider=provider,
                request=check.step_request(step),
                purpose=check.PURPOSE,
                person_id=None,
                user_id=admin.id,
                context=_check_context(config, step, model),
            )
        except ProviderError as exc:
            raise bad_request(f"ai_{exc.code}", exc.message) from exc
        out.append(AiCheckPreviewStep(step=step, preview=egress.preview_read(session, row)))
    session.commit()
    return AiCheckPreview(requires_confirmation=not config.is_local, steps=out)


@router.post("/providers/{provider_id}/check", response_model=AiCheckRead)
def run_check(provider_id: str, body: AiCheckRun, admin: AdminUser, session: SessionDep) -> AiCheckRead:
    """Run "Modell prüfen" steps (default: all) and merge them into the stored result. Local providers run directly;
    cloud providers need a confirmed preview per content step (``confirmations``) and are blocked by "Nur lokal"."""
    config = _get_config(session, provider_id)
    model = body.model or config.model
    steps: list[check.Step] = list(dict.fromkeys(body.steps or check.STEPS))
    confirmations = {c.step: c for c in body.confirmations}
    results: list[dict[str, Any]] = []
    for step in steps:
        if step == "reachable":
            provider = build_provider(session, config, purpose=check.PURPOSE, log_usage=False)
            results.append(run_async(check.check_reachable(provider, model)))
            continue
        provider = check.probe_provider(build_provider(session, config, purpose=check.PURPOSE), model, step)
        ensure_allowed(session, provider, None)
        confirmation = confirmations.get(step)
        if confirmation is None:
            if not provider.is_local:
                raise PreviewRequiredError()
            results.append(run_async(check.run_local_step(provider, step)))
            continue
        row = session.get(AiEgress, confirmation.preview_id)
        if row is None:
            raise not_found("preview")
        row = egress.confirm(
            session,
            preview_id=confirmation.preview_id,
            sha256=confirmation.sha256,
            user_id=admin.id,
            purpose=check.PURPOSE,
            person_id=None,
            context=_check_context(config, step, model),
        )
        results.append(run_async(check.run_egress_step(session, row, step)))
    stored = check.merge(config, model, results, fresh="reachable" in steps)
    session.commit()
    return AiCheckRead.model_validate(stored)


# --- settings ----------------------------------------------------------------------------------
def settings_read(session: Session) -> AiSettingsRead:
    statuses = task_statuses(session)
    return AiSettingsRead(
        local_only=global_local_only(session),
        task_providers=AiTaskProviders(**task_providers(session)),
        effective={s.task: s.effective_id for s in statuses},
        tasks=[
            AiTaskStatus(
                task=s.task,  # type: ignore[arg-type]
                needs_vision=s.needs_vision,
                local_only=s.local_only,
                provider_id=s.provider_id,
                effective_id=s.effective_id,
                warning=s.warning,  # type: ignore[arg-type]
            )
            for s in statuses
        ],
        vision_ocr=bool(get_setting(session, "ai.vision_ocr")),
    )


@router.get("/settings", response_model=AiSettingsRead)
def get_ai_settings(_user: CurrentUser, session: SessionDep) -> AiSettingsRead:
    return settings_read(session)


@router.put("/settings", response_model=AiSettingsRead)
def update_ai_settings(body: AiSettingsUpdate, _admin: AdminUser, session: SessionDep) -> AiSettingsRead:
    if body.local_only is not None:
        set_setting(session, "ai.local_only", body.local_only)
    if body.vision_ocr is not None:
        set_setting(session, "ai.vision_ocr", body.vision_ocr)
    if body.task_providers is not None:
        mapping = body.task_providers.model_dump(by_alias=False)
        for task, provider_id in mapping.items():
            if provider_id and session.get(AiProviderConfig, provider_id) is None:
                raise bad_request("unknown_provider", f"Unknown AI provider for task {task}")
        set_setting(session, TASK_SETTING, {k: v for k, v in mapping.items() if v and k in TASKS} or None)
    session.commit()
    return settings_read(session)


# --- generic preview / run ---------------------------------------------------------------------
def _request_provider(session: Session, body: AiPreviewRequest) -> HttpProvider:
    if body.provider_id:
        config = session.get(AiProviderConfig, body.provider_id)
        if config is None or not config.enabled:
            raise bad_request("unknown_provider", "Unknown or disabled AI provider")
    else:
        config = config_for(session, body.task)
        if config is None:
            raise ApiError(409, "ai_off", "No AI provider is configured")
    return build_provider(session, config, purpose=body.purpose, person_id=body.person_id)


def _ai_request(body: AiPreviewRequest) -> AiRequest:
    return AiRequest(
        task=body.task,
        system=body.system,
        messages=body.messages,
        images=body.images,
        output_schema=body.output_schema,
        max_tokens=body.max_tokens,
    )


def _run_result(result: Any, preview_id: str | None = None) -> AiRunResult:
    if isinstance(result, AiChatResult):
        return AiRunResult(text=result.text, model=result.model, usage=result.usage, preview_id=preview_id)
    return AiRunResult(data=result.data, model=result.model, usage=result.usage, preview_id=preview_id)


@router.post("/preview", response_model=AiPreviewRead, status_code=status.HTTP_201_CREATED)
def create_preview(body: AiPreviewRequest, user: CurrentUser, session: SessionDep) -> AiPreviewRead:
    """Build and store the exact outgoing payload; returns what the egress preview dialog shows."""
    if body.person_id:
        require_person_access(session, user, body.person_id)
    provider = _request_provider(session, body)
    ensure_allowed(session, provider, body.person_id)
    try:
        row = egress.create_preview(
            session,
            provider=provider,
            request=_ai_request(body),
            purpose=body.purpose,
            person_id=body.person_id,
            user_id=user.id,
        )
    except ProviderError as exc:
        raise bad_request(f"ai_{exc.code}", exc.message) from exc
    session.commit()
    return egress.preview_read(session, row)


@router.get("/preview/{preview_id}", response_model=AiPreviewRead)
def get_preview(preview_id: str, user: CurrentUser, session: SessionDep) -> AiPreviewRead:
    row = session.get(AiEgress, preview_id)
    if row is None or row.user_id != user.id or row.status != "pending" or row.display_json is None:
        raise not_found("preview")
    if row.expires_at <= utcnow():
        egress.purge_expired(session)
        session.commit()
        raise not_found("preview")
    if row.subject_person_id is not None:
        require_person_access(session, user, row.subject_person_id)
    return egress.preview_read(session, row)


@router.post("/run", response_model=AiRunResult)
def run_request(body: AiRunRequest, user: CurrentUser, session: SessionDep) -> AiRunResult:
    """Execute a confirmed preview (sends exactly the stored body) or, for local providers, a direct request."""
    if body.preview_id:
        row = session.get(AiEgress, body.preview_id)
        if row is None:
            raise not_found("preview")
        if row.subject_person_id:
            require_person_access(session, user, row.subject_person_id)
        row = egress.confirm(
            session,
            preview_id=body.preview_id,
            sha256=body.sha256 or "",
            user_id=user.id,
            purpose=row.purpose,
            person_id=row.subject_person_id,
        )
        try:
            result = run_async(egress.send(session, row))
        except ProviderError as exc:
            session.commit()
            raise provider_error(exc) from exc
        session.commit()
        return _run_result(result, row.id)
    if body.request is None:
        raise bad_request("missing_request", "Either previewId + sha256 or request is required")
    request = body.request
    if request.person_id:
        require_person_access(session, user, request.person_id)
    provider = _request_provider(session, request)
    ensure_allowed(session, provider, request.person_id)
    if not provider.is_local:
        raise PreviewRequiredError()
    try:
        result = run_async(provider.run(_ai_request(request)))
    except ProviderError as exc:
        session.commit()
        raise provider_error(exc) from exc
    session.commit()
    return _run_result(result)


# --- usage -------------------------------------------------------------------------------------
@router.get("/usage", response_model=Page[AiUsageRead])
def list_usage(
    _admin: AdminUser,
    session: SessionDep,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> Page[AiUsageRead]:
    total = session.scalar(select(func.count()).select_from(AiUsageLog)) or 0
    rows = session.scalars(select(AiUsageLog).order_by(AiUsageLog.created_at.desc()).limit(limit).offset(offset))
    return Page(items=[AiUsageRead.model_validate(r) for r in rows], total=total)


@router.delete("/usage", response_model=OkResponse)
def clear_usage(_admin: AdminUser, session: SessionDep) -> OkResponse:
    session.query(AiUsageLog).delete()
    session.commit()
    return OkResponse()
