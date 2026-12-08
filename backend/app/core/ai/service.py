"""AI service entry points used by capture, Thea and modules.

* ``get_provider(session, person_id=, purpose=)`` - the configured provider for a task or ``None`` (AI off). Task
  defaults: global setting ``ai.task_providers`` ``{task: provider_id}``, else the provider flagged ``is_default``,
  else the first enabled one (local preferred). Tasks that need images (:data:`VISION_TASKS`) fall back to the
  first provider that can read images when the chosen one cannot.
* ``ensure_allowed(session, provider, person_id)`` - raises :class:`LocalOnlyError` (HTTP 403 ``local_only``) when
  the provider is cloud and "Nur lokal" applies globally (``ai.local_only``, default ``GA_LOCAL_ONLY``) or for the
  person (``person.local_only``).
* Local providers can be called directly (``await provider.chat(...)``). Cloud providers need an egress preview:
  ``app.core.ai.egress.create_preview`` -> user confirms -> ``egress.confirm`` + ``egress.send``.

Tasks (Einstellungen › KI › "Modell je Aufgabe"):

``thea``    Thea-Gespräch (questions, statements, document summaries)
``extract`` Erfassung: extraction from document text
``vision``  Erfassung from scans (page images) - needs vision
``images``  Bild-Fragen: imaging slices and the ECG AI selection - needs vision
``ocr``     Texterkennung: scans transcribed by a local vision model while documents are processed - needs vision,
            local only (background processing has no egress preview)
``chat``    everything else (generic requests from the browser)
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.ai.catalog import BY_ID, clamp_parallel
from app.core.ai.contract import AiProvider, LocalOnlyError
from app.core.ai.keystore import resolve_api_key
from app.core.ai.models import AiProviderConfig, AiUsageLog
from app.core.ai.netpolicy import base_url_for
from app.core.ai.providers import PROVIDER_CLASSES, CallRecord, HttpProvider
from app.core.persons.models import Person
from app.core.settings.service import get_setting

Purpose = Literal["chat", "extract", "vision", "thea", "images", "ocr"]
TASKS: tuple[str, ...] = ("thea", "extract", "vision", "images", "ocr", "chat")
VISION_TASKS = frozenset({"vision", "images", "ocr"})
LOCAL_TASKS = frozenset({"ocr"})  # background work without an egress preview
TASK_FALLBACKS: dict[str, tuple[str, ...]] = {
    "thea": ("chat",),
    "chat": ("thea",),
    "extract": (),
    "vision": ("extract",),
    "images": ("vision", "extract"),
    "ocr": ("vision",),
}
TASK_SETTING = "ai.task_providers"
CLOUD_VISION_KINDS = frozenset({"anthropic", "openai"})


def global_local_only(session: Session) -> bool:
    return bool(get_setting(session, "ai.local_only"))


def local_only_for(session: Session, person_id: str | None) -> tuple[bool, bool]:
    """``(global, person)`` local-only flags."""
    person = session.get(Person, person_id) if person_id else None
    return global_local_only(session), bool(person and person.local_only)


def ensure_allowed(session: Session, provider: AiProvider, person_id: str | None) -> None:
    """Raise :class:`LocalOnlyError` if ``provider`` is not local and local-only applies."""
    if provider.is_local:
        return
    global_flag, person_flag = local_only_for(session, person_id)
    if global_flag:
        raise LocalOnlyError("global")
    if person_flag:
        person = session.get(Person, person_id) if person_id else None
        raise LocalOnlyError("person", person.display_name if person else None)


def is_allowed(session: Session, provider: AiProvider, person_id: str | None) -> bool:
    try:
        ensure_allowed(session, provider, person_id)
    except LocalOnlyError:
        return False
    return True


# --- configuration ----------------------------------------------------------------------------
def vision_check(config: AiProviderConfig) -> bool | None:
    """Result of the last "Modell prüfen" vision step for the model that answers images (``None`` = not measured)."""
    check = config.check_json if isinstance(config.check_json, dict) else None
    if not check or check.get("visionModel") != (config.vision_model or config.model):
        return None
    value = check.get("vision")
    return value if isinstance(value, bool) else None


def config_supports_vision(config: AiProviderConfig) -> bool:
    measured = vision_check(config)
    if measured is not None:
        return measured
    if config.kind in CLOUD_VISION_KINDS:
        return True
    return bool(config.supports_vision or config.vision_model)


def task_providers(session: Session) -> dict[str, str | None]:
    raw = get_setting(session, TASK_SETTING) or {}
    if not isinstance(raw, dict):
        raw = {}
    return {task: (raw.get(task) if isinstance(raw.get(task), str) else None) for task in TASKS}


def enabled_configs(session: Session) -> list[AiProviderConfig]:
    rows = session.scalars(
        select(AiProviderConfig).where(AiProviderConfig.enabled.is_(True)).order_by(AiProviderConfig.created_at)
    ).all()
    return [r for r in rows if r.kind in PROVIDER_CLASSES]


def _ordered(configs: list[AiProviderConfig]) -> list[AiProviderConfig]:
    return sorted(configs, key=lambda c: (not c.is_local, c.created_at))


def _chosen(configs: list[AiProviderConfig], mapping: dict[str, str | None], purpose: str) -> AiProviderConfig:
    by_id = {c.id: c for c in configs}
    candidates: list[str | None] = [mapping.get(purpose), *(mapping.get(t) for t in TASK_FALLBACKS.get(purpose, ()))]
    chosen = next((by_id[c] for c in candidates if c and c in by_id), None)
    if chosen is None:
        flagged = [c for c in configs if c.is_default]
        chosen = (flagged or _ordered(configs))[0]
    return chosen


def config_for(session: Session, purpose: str = "chat") -> AiProviderConfig | None:
    configs = enabled_configs(session)
    if not configs:
        return None
    chosen = _chosen(configs, task_providers(session), purpose)
    if purpose in VISION_TASKS and not config_supports_vision(chosen):
        capable = _ordered([c for c in configs if config_supports_vision(c)])
        return capable[0] if capable else None
    return chosen


@dataclass
class TaskStatus:
    task: str
    needs_vision: bool
    local_only: bool
    provider_id: str | None  # explicitly assigned
    effective_id: str | None  # actually used
    warning: str | None  # no_vision | vision_failed | provider_disabled | cloud_background | local_only_blocked


def task_statuses(session: Session) -> list[TaskStatus]:
    """Per task: assignment, the provider actually used and a warning when the assignment does not fit."""
    mapping = task_providers(session)
    configs = enabled_configs(session)
    all_rows = {c.id: c for c in session.scalars(select(AiProviderConfig))}
    local_only = global_local_only(session)
    out: list[TaskStatus] = []
    for task in TASKS:
        effective = config_for(session, task)
        assigned_id = mapping.get(task)
        assigned = all_rows.get(assigned_id) if assigned_id else None
        considered = assigned if assigned is not None else (_chosen(configs, mapping, task) if configs else None)
        warning: str | None = None
        if assigned is not None and not assigned.enabled:
            warning = "provider_disabled"
        elif considered is not None and task in VISION_TASKS and not config_supports_vision(considered):
            warning = "vision_failed" if vision_check(considered) is False else "no_vision"
        elif considered is not None and task in LOCAL_TASKS and not considered.is_local:
            warning = "cloud_background"
        elif considered is not None and not considered.is_local and local_only:
            warning = "local_only_blocked"
        out.append(
            TaskStatus(
                task=task,
                needs_vision=task in VISION_TASKS,
                local_only=task in LOCAL_TASKS,
                provider_id=assigned_id if assigned is not None else None,
                effective_id=effective.id if effective else None,
                warning=warning,
            )
        )
    return out


def build_provider(
    session: Session,
    config: AiProviderConfig,
    *,
    purpose: str = "",
    person_id: str | None = None,
    egress_id: str | None = None,
    log_usage: bool = True,
) -> HttpProvider:
    """Instantiate the provider of ``config``; every call is logged (without content) into ``session``."""
    cls = PROVIDER_CLASSES[config.kind]
    api_key, source = resolve_api_key(session, config)
    entry = BY_ID.get(config.preset or "")
    on_call: Callable[[CallRecord], None] | None = None
    if log_usage:

        def record_usage(record: CallRecord) -> None:
            session.add(
                AiUsageLog(
                    provider_id=config.id,
                    provider_kind=config.kind,
                    provider_name=config.name,
                    is_local=config.is_local,
                    model=record.model,
                    operation=record.operation,
                    purpose=purpose,
                    subject_person_id=person_id,
                    status=record.status,
                    error_code=record.error_code,
                    duration_ms=record.duration_ms,
                    bytes_out=record.bytes_out,
                    bytes_in=record.bytes_in,
                    input_tokens=record.usage.input_tokens,
                    output_tokens=record.usage.output_tokens,
                    egress_id=egress_id,
                )
            )

        on_call = record_usage

    return cls(
        name=config.name,
        model=config.model,
        base_url=base_url_for(config.kind, config.base_url, config.preset),
        is_local=config.is_local,
        api_key=api_key,
        config_id=config.id,
        vision_model=config.vision_model,
        supports_vision=config_supports_vision(config),
        max_tokens=config.max_tokens,
        timeout=float(config.timeout_seconds),
        on_call=on_call,
        preset=config.preset,
        reasoning=config.reasoning if entry is None or entry.reasoning else None,
        parallel_requests=clamp_parallel(config.parallel_requests, config.preset),
        key_target=config.key_target if source == "stored" else None,
        api_version=config.api_version,
        stream=bool(entry and entry.streaming),
    )


def get_provider(session: Session, *, person_id: str | None = None, purpose: Purpose = "chat") -> AiProvider | None:
    """The configured provider for ``purpose`` or ``None`` (AI off)."""
    config = config_for(session, purpose)
    if config is None:
        return None
    return build_provider(session, config, purpose=purpose, person_id=person_id)


def provider_summary(provider: Any) -> dict[str, Any]:
    return {
        "id": getattr(provider, "id", None),
        "name": provider.name,
        "kind": provider.kind,
        "model": provider.model,
        "is_local": provider.is_local,
    }
