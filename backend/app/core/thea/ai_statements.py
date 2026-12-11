"""AI statements (thea.md §6): off by default (setting ``thea.ai_statements``). Local provider: on click, or
automatically with ``thea.proactive_ai``. Cloud provider: only on click, after the egress preview. They run as job
``thea.statements``, pass the guard (one correction round for local models, none for cloud - a second cloud call
would send an unseen payload) and are cached per context hash + data_version + model."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.ai import egress
from app.core.ai.contract import AiExtractResult, AiMessage, LocalOnlyError, PreviewRequiredError, ProviderError
from app.core.ai.models import AiEgress
from app.core.ai.providers import HttpProvider
from app.core.ai.service import ensure_allowed, get_provider, is_allowed
from app.core.auth.models import User
from app.core.jobs.contract import JobContext
from app.core.jobs.service import enqueue
from app.core.settings.service import get_setting
from app.core.thea import persona
from app.core.thea.contract import (
    SOURCES_REQUIRED,
    ResolvedTheaContext,
    TheaAiInfo,
    TheaAiOptions,
    TheaContext,
    TheaFact,
    TheaStatement,
    statement_id,
)
from app.core.thea.facts import collect_facts
from app.core.thea.guard import correction_text, get_guard
from app.core.thea.models import TheaStatementCache
from app.db import session_settings
from app.errors import ApiError
from app.plugins import Registry

log = logging.getLogger(__name__)
JOB = "thea.statements"


def enabled_for(session: Session, user_id: str) -> bool:
    return bool(get_setting(session, "thea.ai_statements", user_id, default=False))


def cache_key(resolved: ResolvedTheaContext, provider: HttpProvider) -> str:
    ctx = resolved.ctx
    raw = json.dumps(
        [
            resolved.user.id,
            ctx.module,
            ctx.screen,
            resolved.person_id,
            sorted(f"{e.type}:{e.id}" for e in resolved.entities),
            f"{resolved.selection.type}:{resolved.selection.id}" if resolved.selection else None,
            ctx.field.name if ctx.field else None,
            ctx.range.model_dump(mode="json") if ctx.range else None,
            resolved.data_version,
            provider.id,
            provider.model,
        ],
        separators=(",", ":"),
    )
    return hashlib.sha256(raw.encode()).hexdigest()


def _cached(session: Session, key: str) -> TheaStatementCache | None:
    return session.scalar(select(TheaStatementCache).where(TheaStatementCache.cache_key == key))


AiPart = tuple[TheaAiInfo, TheaAiOptions, list[TheaStatement]]


def _info(row: TheaStatementCache | None, provider: HttpProvider) -> tuple[TheaAiInfo, TheaAiOptions]:
    info = TheaAiInfo(state=row.state if row else "off", job_id=row.job_id if row else None)  # type: ignore[arg-type]
    options = TheaAiOptions(
        available=True,
        requires_preview=not provider.is_local,
        error=row.error if row and row.state == "error" else None,
    )
    return info, options


def current(session: Session, registry: Registry, resolved: ResolvedTheaContext) -> AiPart:
    """AI part of ``POST /thea/statements``: cached statements, running state or an automatic local start."""
    if not enabled_for(session, resolved.user.id) or resolved.person is None:
        return TheaAiInfo(), TheaAiOptions(), []
    provider = get_provider(session, person_id=resolved.person_id, purpose="thea")
    if not isinstance(provider, HttpProvider):
        return TheaAiInfo(), TheaAiOptions(), []
    if not is_allowed(session, provider, resolved.person_id):
        return TheaAiInfo(state="blocked"), TheaAiOptions(requires_preview=not provider.is_local), []
    key = cache_key(resolved, provider)
    row = _cached(session, key)
    if row is not None:
        statements = [TheaStatement.model_validate(s) for s in row.statements_json] if row.state == "ready" else []
        return (*_info(row, provider), statements)
    if provider.is_local and get_setting(session, "thea.proactive_ai", resolved.user.id):
        row = start(session, registry, resolved, provider=provider)
        return (*_info(row, provider), [])
    return (*_info(None, provider), [])


def start(
    session: Session,
    registry: Registry,
    resolved: ResolvedTheaContext,
    *,
    provider: HttpProvider,
    egress_id: str | None = None,
) -> TheaStatementCache:
    """Queue the job (dedupe per cache key). Caller commits."""
    key = cache_key(resolved, provider)
    row = _cached(session, key)
    if row is not None and row.state in ("queued", "running"):
        return row
    if row is None:
        row = TheaStatementCache(
            cache_key=key,
            user_id=resolved.user.id,
            subject_person_id=resolved.person_id,
            module=resolved.module,
            data_version=resolved.data_version,
            provider_id=provider.id,
            model=provider.model,
        )
        session.add(row)
    row.state, row.error, row.statements_json = "queued", None, []
    session.flush()
    job = enqueue(
        session,
        JOB,
        {
            "context": resolved.ctx.model_dump(mode="json", by_alias=True),
            "user_id": resolved.user.id,
            "cache_key": key,
            "egress_id": egress_id,
        },
        target=("thea_statement_cache", row.id),
        max_attempts=2,  # no person_id: a job row with person_id would bump data_version (= the cache key)
    )
    row.job_id = job.id
    return row


def build_request(session: Session, registry: Registry, resolved: ResolvedTheaContext, facts: list[TheaFact]) -> Any:
    from app.core.thea.service import collect_statements

    rules = [s.text for s in collect_statements(session, registry, resolved)]
    return persona.statements_request(
        lang=resolved.lang, facts=facts, view_text=resolved.ctx.view_text, rule_texts=rules
    )


def to_statements(
    data: dict[str, Any], facts: list[TheaFact], resolved: ResolvedTheaContext, catalog_dir: Path | None = None
) -> tuple[list[TheaStatement], list[str]]:
    """Validated KI statements and the guard problems (as correction text lines)."""
    guard = get_guard(catalog_dir)
    by_id = {f.id: f for f in facts}
    out: list[TheaStatement] = []
    problems: list[str] = []
    items = data.get("statements") if isinstance(data, dict) else None
    for item in (items if isinstance(items, list) else [])[:3]:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or "hinweis")
        text = str(item.get("text") or "").strip()
        if kind not in ("verlauf", "erklaerung", "arztfrage", "hinweis") or not text:
            continue
        result = guard.check(text, facts=facts)
        if not result.ok:
            problems.append(correction_text(result, resolved.lang))
            continue
        ids = [str(s) for s in item.get("sourceIds") or [] if str(s) in by_id]
        sources = [by_id[i].source for i in ids]
        if kind in SOURCES_REQUIRED and not sources:
            continue
        out.append(
            TheaStatement(
                id=statement_id(
                    f"ki:{kind}",
                    resolved.module,
                    [*ids, hashlib.sha256(text.encode()).hexdigest()[:8]],
                    resolved.data_version,
                ),
                kind=kind,  # type: ignore[arg-type]
                text=text[:200],
                sources=sources,
                origin="ki",
                module=resolved.module,
            )
        )
    return out, problems


def statements_job(ctx: JobContext) -> dict[str, Any] | None:
    from app.core.thea.service import resolve_context

    session = ctx.session
    catalog_dir = session_settings(session).catalog_dir
    row = _cached(session, str(ctx.payload.get("cache_key")))
    if row is None:
        return {"skipped": "cache row gone"}
    user = session.get(User, str(ctx.payload.get("user_id")))
    if user is None:
        session.delete(row)
        session.commit()
        return {"skipped": "user gone"}
    row.state = "running"
    session.commit()
    try:
        resolved = resolve_context(session, user, TheaContext.model_validate(ctx.payload["context"]), ctx.registry)
        facts = collect_facts(session, ctx.registry, resolved)
        egress_id = ctx.payload.get("egress_id")
        local_provider: HttpProvider | None = None
        request: Any = None
        if egress_id:
            preview = session.get(AiEgress, str(egress_id))
            if preview is None:
                raise ApiError(409, "preview_stale", "preview gone")
            result = asyncio.run(egress.send(session, preview))
        else:
            provider = get_provider(session, person_id=resolved.person_id, purpose="thea")
            if not isinstance(provider, HttpProvider):
                raise ApiError(409, "ai_off", "No AI provider")
            ensure_allowed(session, provider, resolved.person_id)
            request = build_request(session, ctx.registry, resolved, facts)
            result = asyncio.run(provider.run(request))
            local_provider = provider
        if not isinstance(result, AiExtractResult):
            raise ProviderError("invalid_json", "no JSON")
        statements, problems = to_statements(result.data, facts, resolved, catalog_dir)
        if problems and local_provider is not None:
            # The first call left its usage-log row in the session: write it now, so that the (slow) correction
            # call does not run inside an open write transaction (it would block every upload meanwhile).
            session.commit()
            retry = request.model_copy(
                update={
                    "messages": [
                        *request.messages,
                        AiMessage(role="assistant", content=json.dumps(result.data, ensure_ascii=False)),
                        AiMessage(role="user", content="\n".join(problems)),
                    ]
                }
            )
            second = asyncio.run(local_provider.run(retry))
            if isinstance(second, AiExtractResult):
                statements, _problems = to_statements(second.data, facts, resolved, catalog_dir)
        row.statements_json = [s.model_dump(mode="json", by_alias=True) for s in statements]
        row.state, row.error = "ready", None
    except (ProviderError, LocalOnlyError, PreviewRequiredError, ApiError) as exc:
        code = getattr(exc, "code", "error")
        row.state, row.error = "error", str(code)[:80]
        log.info("Thea AI statements failed (%s)", code)
    session.commit()
    return {"state": row.state, "count": len(row.statements_json)}
