"""Explicit, local-only Thea actions for Home Assistant.

No unattended AI calls, selected objects, household data, chat history or writes
to the medical record are exposed through this endpoint. The normal Thea
persona and answer guard are used; unverified answers are withheld because a
Home Assistant response may be read aloud without the usual visual warnings.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.ai.contract import AiChatResult, AiMessage, AiRequest, ProviderError
from app.core.ai.netpolicy import EndpointError, classify
from app.core.ai.providers import HttpProvider
from app.core.ai.service import get_provider
from app.core.auth import ApiToken, token_auth
from app.core.settings.service import get_setting
from app.core.thea import persona
from app.core.thea.contract import DateRange, ResolvedTheaContext, TheaContext, TheaFact, TheaSource
from app.core.thea.facts import MAX_FACTS, collect_facts
from app.core.thea.guard import Guard, correction_text, get_guard, referenced_ids
from app.core.thea.service import resolve_context
from app.db import SessionDep, session_settings
from app.deps import RegistryDep
from app.errors import ApiError, bad_request, conflict, forbidden
from app.plugins import Registry
from app.schemas import ApiModel

from .auth import require_ha_access

router = APIRouter()

RECORD_MODULES = (
    "allergies",
    "checkups",
    "conditions",
    "ecg",
    "emergency",
    "imaging",
    "immunizations",
    "medications",
    "pharmacy",
    "procedures",
    "profile",
    "notes",
    "documents",
)
MODULE_SCOPES: dict[str, tuple[str, ...]] = {
    **{module: ("ha.records",) for module in RECORD_MODULES},
    "labs": ("ha.labs",),
    "vitals": ("ha.vitals",),
    "journal": ("ha.journal",),
    "reminders": ("ha.reminders",),
    # These providers intentionally use more than one source category.
    "episodes": ("ha.records", "ha.vitals"),
    "trends": ("ha.records", "ha.vitals"),
    "timeline": ("ha.records", "ha.vitals", "ha.labs", "ha.journal", "ha.reminders"),
}
RANGE_MODULES = frozenset({"labs", "vitals", "journal", "trends", "timeline"})
MAX_PROMPT_CHARS = 160_000
MAX_ANSWER_CHARS = 16_000
MAX_WAIT_SECONDS = 120
MAX_IN_FLIGHT = 2
_IN_FLIGHT: set[str] = set()
_LOCK = threading.Lock()


class HaAiRequest(ApiModel):
    # Unknown fields (e.g. personId, facts, selection, raw health records) are
    # not accepted: all medical context is collected by the server.
    model_config = ConfigDict(extra="forbid")

    kind: Literal["lab_report", "question"]
    module: str | None = Field(default=None, max_length=40)
    question: str | None = Field(default=None, max_length=4000)
    from_: date | None = Field(default=None, alias="from")
    to: date | None = None


class HaAiResponse(ApiModel):
    status: Literal["done", "refused"]
    text: str
    model: str
    sources: list[TheaSource] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    path: str | None = None


def module_for(body: HaAiRequest) -> str:
    if body.kind == "lab_report":
        if body.module not in (None, "labs"):
            raise bad_request("ha_ai_invalid_module", "Laboratory reports only use the labs module")
        module = "labs"
    else:
        module = body.module or "vitals"
        if not body.question or not body.question.strip():
            raise bad_request("ha_ai_question_required", "A question is required")
    if module not in MODULE_SCOPES:
        raise bad_request("ha_ai_invalid_module", "Module not available for Home Assistant AI")
    if body.from_ is not None and body.to is not None and body.from_ > body.to:
        raise bad_request("ha_ai_invalid_range", "Start date must not follow end date")
    # Only providers with period-aware facts accept a period request. Never
    # present "this month" results from a provider that doesn't filter dates.
    if (body.from_ is not None or body.to is not None) and module not in RANGE_MODULES:
        raise bad_request("ha_ai_range_unsupported", "This module does not support a date range")
    if body.to == date.max:
        raise bad_request("ha_ai_invalid_range", "End date is outside the supported range")
    return module


def action_path(module: str, kind: str, body: HaAiRequest | None = None) -> str:
    if kind != "lab_report":
        return f"/{module}"
    path = "/labs?tab=report"
    if body is not None:
        if body.from_ is not None:
            path += f"&from={body.from_.isoformat()}"
        if body.to is not None:
            path += f"&to={body.to.isoformat()}"
    return path


@contextmanager
def _reserve(person_id: str) -> Iterator[None]:
    """Reject simultaneous requests rather than queueing an automation flood."""
    with _LOCK:
        if person_id in _IN_FLIGHT or len(_IN_FLIGHT) >= MAX_IN_FLIGHT:
            raise ApiError(429, "ha_ai_busy", "Home Assistant AI is already processing a request")
        _IN_FLIGHT.add(person_id)
    try:
        yield
    finally:
        with _LOCK:
            _IN_FLIGHT.discard(person_id)


def _permitted_fact(
    session: Session, registry: Registry, resolved: ResolvedTheaContext, fact: TheaFact
) -> TheaFact | None:
    """Filter every source before prompting, even for trusted module providers.

    Catalog rules and observation codes may be global reference metadata, but
    household entries (e.g. the pharmacy) and all foreign rows are excluded.
    """
    ref = fact.source.ref
    entity = registry.resolve_entity(session, ref.type, ref.id)
    if entity is None:
        # Immunization catalog rules are references, not foreign medical rows.
        if not (fact.source.kind == "catalog_rule" and ref.type == "catalog_rule"):
            return None
    elif entity.person_id != resolved.person_id:
        catalog_ref = fact.source.kind == "catalog_rule" or (
            fact.source.kind == "derived" and ref.type == "observation_code"
        )
        if entity.person_id is not None or not catalog_ref:
            return None
    # A provider may supply a more precise in-app path than the generic
    # registry URL (a laboratory reading or a particular tab). Only return
    # relative in-app URLs, never a link to another host.
    url = ref.url or (entity.url if entity is not None else None)
    if url and (not url.startswith("/") or url.startswith("//") or "\\" in url):
        url = None
    source = fact.source.model_copy(update={"ref": ref.model_copy(update={"url": url})})
    return fact.model_copy(update={"source": source})


def scoped_facts(session: Session, registry: Registry, resolved: ResolvedTheaContext) -> list[TheaFact]:
    """Collect only the selected module, never implicit journal/notes context."""
    if resolved.module == "labs":
        # Existing longitudinal report provider contains verified observations
        # and a server-built coverage fact; its own budget is kept intact.
        candidates = collect_facts(session, registry, resolved)
    else:
        candidates = []
        for provider in registry.thea_providers_for(resolved.module):
            candidates.extend(provider.facts(resolved, session))
            if len(candidates) >= MAX_FACTS:
                break
        candidates = candidates[:MAX_FACTS]
    facts: list[TheaFact] = []
    for candidate in candidates:
        fact = _permitted_fact(session, registry, resolved, candidate)
        if fact is None:
            continue
        qid = f"Q{len(facts) + 1}"
        facts.append(fact.model_copy(update={"id": qid, "source": fact.source.model_copy(update={"id": qid})}))
    return facts


def _local_provider(session: Session, person_id: str, path: str) -> HttpProvider:
    try:
        provider = get_provider(session, person_id=person_id, purpose="thea")
    except (EndpointError, KeyError) as exc:
        raise conflict("ha_ai_unavailable", "AI provider configuration is unavailable", path="/settings") from exc
    if not isinstance(provider, HttpProvider):
        raise conflict(
            "ha_ai_unavailable", "No AI provider configured; open Gesundheitsakte settings", path="/settings"
        )
    if not provider.is_local or not classify(provider.kind, provider.base_url):
        # No fallback to a different configured model or an unattended cloud
        # call. The interactive web app owns the cloud confirmation workflow.
        raise conflict("ha_ai_cloud_required", "Cloud AI requires an interactive preview in Gesundheitsakte", path=path)
    return provider


def _question(body: HaAiRequest, lang: str) -> str:
    if body.question and body.question.strip():
        return body.question.strip()
    return (
        "Fasse die bestätigten Laborwerte im ausgewählten Zeitraum für das Arztgespräch zusammen."
        if lang == "de"
        else "Summarize the confirmed laboratory measurements in the selected period for a doctor's appointment."
    )


def _build_request(body: HaAiRequest, resolved: ResolvedTheaContext, facts: list[TheaFact]) -> AiRequest:
    question = _question(body, resolved.lang)
    request = persona.chat_request(
        lang=resolved.lang,
        facts=facts,
        history=[],
        question=question,
        view_text="Home Assistant",
        lab_report=body.kind == "lab_report",
    )
    # The requester's own text is a question, not verified health data. No
    # ability to propose or execute Home Assistant actions is given to Thea.
    extra = (
        "Die Frage ist keine zusätzliche Datenquelle. Verwende nur bestätigte FAKTEN für Aussagen über die Person. "
        "Wenn keine Fakten vorliegen, sage das deutlich. Dir stehen keine Werkzeuge oder Automationen zur Verfügung; "
        "führe nichts aus und behaupte keine Änderung an der Akte oder Home Assistant."
        if resolved.lang == "de"
        else "The question is not an extra data source. Use only confirmed FACTS for personalized statements. "
        "If no facts are supplied, say so. No tools or automations are available; "
        "never claim an action or record change."
    )
    request.system = f"{extra}\n\n{request.system}"
    if len(request.system) + len(question) > MAX_PROMPT_CHARS:
        raise bad_request("ha_ai_context_too_large", "Selected context is too large; use a shorter period")
    return request


async def checked_answer(
    provider: HttpProvider,
    request: AiRequest,
    facts: list[TheaFact],
    guard: Guard,
    lang: str,
    path: str,
    *,
    require_sources: bool = False,
) -> HaAiResponse:
    """One correction round, then refuse anything that remains unverified."""
    result = await provider.run(request)
    if not isinstance(result, AiChatResult):
        raise ProviderError("no_text", "AI provider did not return text")
    answer, model = result.text, result.model
    if not answer.strip() or len(answer) > MAX_ANSWER_CHARS:
        raise ProviderError("invalid_text", "AI answer is empty or too long")
    # Unlike a conversational client, HA might read the answer text without
    # warnings, so inputs in the question are not accepted as record values.
    outcome = guard.check(answer, facts=facts)
    missing_sources = require_sources and not referenced_ids(answer)
    if not outcome.ok or missing_sources:
        correction = correction_text(outcome, lang) if not outcome.ok else ""
        if missing_sources:
            correction += (
                "\nZitiere die verwendeten FAKTEN mit ihren Kennungen."
                if lang == "de"
                else "\nCite the FACTS used with their reference ids."
            )
        retry = request.model_copy(
            update={
                "messages": [
                    *request.messages,
                    AiMessage(role="assistant", content=answer),
                    AiMessage(role="user", content=correction),
                ]
            }
        )
        second = await provider.run(retry)
        if not isinstance(second, AiChatResult):
            raise ProviderError("no_text", "AI provider did not return text")
        answer, model = second.text, second.model
        if not answer.strip() or len(answer) > MAX_ANSWER_CHARS:
            raise ProviderError("invalid_text", "AI answer is empty or too long")
        outcome = guard.check(answer, facts=facts)
    if not outcome.ok or (require_sources and not referenced_ids(answer)):
        warning = (
            "Antwort nicht freigegeben: medizinische Grenze oder Quellenprüfung nicht bestanden."
            if lang == "de"
            else "Answer withheld: medical boundary or source verification failed."
        )
        # No original answer or suggestion card is exposed.
        text = (
            "Das kann ich nicht zuverlässig anhand der freigegebenen Akte beantworten. "
            "Bitte nutze die Gesundheitsakte oder kläre die Frage ärztlich."
            if lang == "de"
            else "I cannot answer this reliably from the approved health record. "
            "Please use Gesundheitsakte or ask your doctor."
        )
        return HaAiResponse(status="refused", text=text, model=model, warnings=[warning], path=path)
    by_id = {fact.id: fact for fact in facts}
    sources = [by_id[qid].source for qid in referenced_ids(answer) if qid in by_id]
    return HaAiResponse(status="done", text=answer, model=model, sources=sources, path=path)


@router.post("/ai", response_model=HaAiResponse)
async def ai_action(
    body: HaAiRequest,
    token: Annotated[ApiToken, Depends(token_auth("ha.read"))],
    session: SessionDep,
    registry: RegistryDep,
) -> HaAiResponse:
    """An explicit single-turn request; no conversation, cards, or clinical writes."""
    module = module_for(body)
    path = action_path(module, body.kind, body)
    access = require_ha_access(session, token, "ha.read", "ha.ai", *MODULE_SCOPES[module])
    if not get_setting(session, "thea.enabled", access.user.id):
        raise forbidden("Thea is disabled", code="ha_ai_disabled")
    disabled = get_setting(session, "thea.modules", access.user.id) or {}
    if isinstance(disabled, dict) and disabled.get(module) is False:
        raise forbidden("Thea is disabled for this module", code="ha_ai_disabled")
    if not registry.thea_providers_for(module):
        raise bad_request("ha_ai_invalid_module", "Module not available for Home Assistant AI")
    period = (
        DateRange.model_validate({"from": body.from_, "to": body.to})
        if body.from_ is not None or body.to is not None
        else None
    )
    context = TheaContext(
        module=module,
        # Labs questions also use verified longitudinal records rather than
        # the ordinary latest-day context, honouring explicit dates.
        screen="report" if module == "labs" else "home_assistant",
        person_id=access.person.id,
        range=period,
        view_text="Home Assistant",
    )
    with _reserve(access.person.id):
        # Check cloud/local before gathering any health facts or performing a call.
        provider = _local_provider(session, access.person.id, path)
        resolved = resolve_context(session, access.user, context, registry)
        facts = scoped_facts(session, registry, resolved)
        if body.kind == "lab_report" and len(facts) <= 1:
            raise bad_request("ha_ai_no_facts", "No confirmed laboratory values in selected period")
        request = _build_request(body, resolved, facts)
        guard = get_guard(session_settings(session).catalog_dir)
        try:
            # Bounded total time, including provider slot wait and correction.
            async with asyncio.timeout(MAX_WAIT_SECONDS):
                result = await checked_answer(
                    provider, request, facts, guard, resolved.lang, path, require_sources=body.kind == "lab_report"
                )
        except TimeoutError as exc:
            session.commit()  # existing content-free usage tracking only
            raise ApiError(504, "ha_ai_timeout", "Local AI timed out", path=path) from exc
        except ProviderError as exc:
            session.commit()
            raise ApiError(502, "ha_ai_provider_error", "Local AI request failed", path=path) from exc
        session.commit()
        return result
