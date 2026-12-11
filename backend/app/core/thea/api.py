"""Thea endpoints (thea.md §4): status, settings, rule + AI statements, dismiss, ask (preview + SSE), cancel,
threads, cards."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.ai import egress
from app.core.ai.contract import AiImage, AiRequest, PreviewRequiredError, ProviderError
from app.core.ai.providers import HttpProvider
from app.core.ai.service import ensure_allowed, get_provider, local_only_for
from app.core.auth import CurrentUser, require_person_access
from app.core.auth.models import User
from app.core.capture.extract import page_image
from app.core.documents.models import Document
from app.core.settings.service import get_setting, set_setting
from app.core.thea import ai_statements, persona
from app.core.thea.ask import (
    AskRun,
    cancel_run,
    card_target,
    history,
    message_hash,
    register_run,
    stream,
    thread_for,
)
from app.core.thea.cards import apply_card, stale_check
from app.core.thea.contract import (
    ResolvedTheaContext,
    TheaAiInfo,
    TheaContext,
    TheaStatementsResponse,
)
from app.core.thea.egress_cover import cover_of, is_covered
from app.core.thea.facts import collect_facts
from app.core.thea.models import TheaCard, TheaDismissal, TheaMessage, TheaThread
from app.core.thea.schemas import (
    TheaAiStatementsPreview,
    TheaAiStatementsRequest,
    TheaAskBody,
    TheaAskPreview,
    TheaAskRequest,
    TheaCardCreate,
    TheaCardDecision,
    TheaCardRead,
    TheaMessageRead,
    TheaSettingsRead,
    TheaSettingsUpdate,
    TheaThreadCreate,
    TheaThreadDetail,
    TheaThreadRead,
)
from app.core.thea.service import collect_statements, resolve_context
from app.db import SessionDep, new_id, session_settings
from app.deps import RegistryDep
from app.errors import ApiError, bad_request, not_found
from app.plugins import Registry
from app.schemas import ApiModel, OkResponse

router = APIRouter()


class LocalOnlyState(ApiModel):
    global_: bool = Field(alias="global")
    person: bool


class TheaStatus(ApiModel):
    enabled: bool
    ai: Literal["aus", "lokal", "cloud", "gesperrt"]
    provider: str | None = None
    model: str | None = None
    local_only: LocalOnlyState


@router.get("/status", response_model=TheaStatus)
def thea_status(user: CurrentUser, session: SessionDep, person_id: str | None = None) -> TheaStatus:
    if person_id:
        require_person_access(session, user, person_id)
    global_flag, person_flag = local_only_for(session, person_id)
    provider = get_provider(session, person_id=person_id, purpose="thea")
    if provider is None:
        ai = "aus"
    elif not provider.is_local and (global_flag or person_flag):
        ai = "gesperrt"
    else:
        ai = "lokal" if provider.is_local else "cloud"
    return TheaStatus(
        enabled=bool(get_setting(session, "thea.enabled", user.id)),
        ai=ai,
        provider=provider.name if provider else None,
        model=provider.model if provider else None,
        local_only=LocalOnlyState.model_validate({"global": global_flag, "person": person_flag}),
    )


# --- settings ----------------------------------------------------------------------------------
def _settings(session: Session, user: User) -> TheaSettingsRead:
    modules = get_setting(session, "thea.modules", user.id) or {}
    return TheaSettingsRead(
        enabled=bool(get_setting(session, "thea.enabled", user.id)),
        modules={k: bool(v) for k, v in modules.items()} if isinstance(modules, dict) else {},
        proactive_ai=bool(get_setting(session, "thea.proactive_ai", user.id)),
        ai_statements=bool(get_setting(session, "thea.ai_statements", user.id, default=False)),
    )


@router.get("/settings", response_model=TheaSettingsRead)
def get_thea_settings(user: CurrentUser, session: SessionDep) -> TheaSettingsRead:
    return _settings(session, user)


@router.put("/settings", response_model=TheaSettingsRead)
def update_thea_settings(body: TheaSettingsUpdate, user: CurrentUser, session: SessionDep) -> TheaSettingsRead:
    values = {
        "thea.enabled": body.enabled,
        "thea.modules": body.modules,
        "thea.proactive_ai": body.proactive_ai,
        "thea.ai_statements": body.ai_statements,
    }
    for key, value in values.items():
        if value is not None:
            set_setting(session, key, value, user_id=user.id)
    session.commit()
    return _settings(session, user)


# --- statements --------------------------------------------------------------------------------
def _dismissed(session: Session, user: User) -> set[str]:
    return set(session.scalars(select(TheaDismissal.statement_id).where(TheaDismissal.user_id == user.id)))


@router.post("/statements", response_model=TheaStatementsResponse)
def thea_statements(
    ctx: TheaContext, user: CurrentUser, session: SessionDep, registry: RegistryDep
) -> TheaStatementsResponse:
    """Rule statements of the module's TheaProviders plus cached/queued AI statements (if enabled)."""
    resolved = resolve_context(session, user, ctx, registry)
    statements = collect_statements(session, registry, resolved)
    ai, options, ai_items = ai_statements.current(session, registry, resolved)
    hidden = _dismissed(session, user)
    session.commit()  # an automatic local AI start was queued
    return TheaStatementsResponse(
        statements=[s for s in [*statements, *ai_items] if s.id not in hidden],
        data_version=resolved.data_version,
        ai=ai,
        ai_options=options,
    )


@router.post("/statements/{statement_id}/dismiss", response_model=OkResponse)
def dismiss_statement(statement_id: str, user: CurrentUser, session: SessionDep) -> OkResponse:
    """Hide a statement until its fingerprint changes."""
    if len(statement_id) > 64:
        raise bad_request("invalid_statement_id", "Statement id too long")
    exists = session.scalar(
        select(TheaDismissal.id).where(TheaDismissal.user_id == user.id, TheaDismissal.statement_id == statement_id)
    )
    if exists is None:
        session.add(TheaDismissal(user_id=user.id, statement_id=statement_id))
        session.commit()
    return OkResponse()


@router.delete("/statements/dismissed", response_model=OkResponse)
def reset_dismissed(user: CurrentUser, session: SessionDep) -> OkResponse:
    session.query(TheaDismissal).filter(TheaDismissal.user_id == user.id).delete()
    session.commit()
    return OkResponse()


def _ai_provider(session: Session, resolved: ResolvedTheaContext) -> HttpProvider:
    if resolved.person is None:
        raise ApiError(409, "family_context", "AI statements need a selected person")
    provider = get_provider(session, person_id=resolved.person_id, purpose="thea")
    if not isinstance(provider, HttpProvider):
        raise ApiError(409, "ai_off", "No AI provider is configured")
    ensure_allowed(session, provider, resolved.person_id)
    return provider


def _statements_context(resolved: ResolvedTheaContext) -> dict[str, object]:
    return {"cache_key_dv": resolved.data_version, "module": resolved.module, "screen": resolved.ctx.screen}


@router.post("/statements/ai/preview", response_model=TheaAiStatementsPreview, status_code=status.HTTP_201_CREATED)
def ai_statements_preview(
    body: TheaAiStatementsRequest, user: CurrentUser, session: SessionDep, registry: RegistryDep
) -> TheaAiStatementsPreview:
    """Egress preview for "Thea genauer fragen" with a cloud provider."""
    resolved = resolve_context(session, user, body.context, registry)
    provider = _ai_provider(session, resolved)
    facts = collect_facts(session, registry, resolved)
    request = ai_statements.build_request(session, registry, resolved, facts)
    try:
        row = egress.create_preview(
            session,
            provider=provider,
            request=request,
            purpose="thea.statements",
            person_id=resolved.person_id,
            user_id=user.id,
            context=_statements_context(resolved),
        )
    except ProviderError as exc:
        raise bad_request(f"ai_{exc.code}", exc.message) from exc
    session.commit()
    return TheaAiStatementsPreview(preview=egress.preview_read(session, row))


@router.post("/statements/ai", response_model=TheaAiInfo, status_code=status.HTTP_202_ACCEPTED)
def ai_statements_start(
    body: TheaAiStatementsRequest, user: CurrentUser, session: SessionDep, registry: RegistryDep
) -> TheaAiInfo:
    """ "Thea genauer fragen": queue AI statements (cloud: only with the confirmed preview)."""
    resolved = resolve_context(session, user, body.context, registry)
    provider = _ai_provider(session, resolved)
    egress_id = None
    if body.preview_id:
        row = egress.confirm(
            session,
            preview_id=body.preview_id,
            sha256=body.preview_sha256 or "",
            user_id=user.id,
            purpose="thea.statements",
            person_id=resolved.person_id,
            context=_statements_context(resolved),
        )
        egress_id = row.id
    elif not provider.is_local:
        raise PreviewRequiredError()
    cache = ai_statements.start(session, registry, resolved, provider=provider, egress_id=egress_id)
    session.commit()
    return TheaAiInfo(state="queued", job_id=cache.job_id)


# --- ask ---------------------------------------------------------------------------------------
def _ask_setup(
    session: Session, user: User, registry: Registry, body: TheaAskRequest
) -> tuple[ResolvedTheaContext, HttpProvider, TheaThread]:
    resolved = resolve_context(session, user, body.context, registry)
    is_report = resolved.module == "labs" and resolved.ctx.screen == "report"
    if is_report:
        if resolved.person_id is None:
            raise bad_request("invalid_report_person", "A lab report requires one selected person")
        period = resolved.ctx.range
        if period and period.from_ is not None and period.to is not None and period.from_ > period.to:
            raise bad_request("invalid_date_range", "The start date must not be after the end date")
    provider = get_provider(session, person_id=resolved.person_id, purpose="thea")
    if not isinstance(provider, HttpProvider):
        raise ApiError(409, "ai_off", "No AI provider is configured")
    ensure_allowed(session, provider, resolved.person_id)
    if is_report:
        # A report has an isolated thread without archiving/replacing the
        # user's ordinary ongoing chat. A supplied report thread never falls
        # back to an unrelated conversation, even of the same person.
        if body.thread_id:
            thread = session.get(TheaThread, body.thread_id)
            if (
                thread is None
                or thread.user_id != user.id
                or thread.subject_person_id != resolved.person_id
                or not thread.archived
                or thread.title not in ("Laborbericht", "Lab report")
            ):
                raise not_found("thread")
        else:
            thread = TheaThread(
                user_id=user.id,
                subject_person_id=resolved.person_id,
                title="Lab report" if resolved.lang == "en" else "Laborbericht",
                archived=True,
            )
            session.add(thread)
            session.flush()
    else:
        thread = thread_for(session, user.id, resolved.person_id, body.thread_id)
    return resolved, provider, thread


def _page_in_view(session: Session, resolved: ResolvedTheaContext, provider: HttpProvider) -> list[AiImage]:
    """The document page the person is looking at, as an image for a model that reads images: tables, curves and
    handwriting come through text recognition garbled (thea.md §6)."""
    selection = resolved.selection
    if selection is None or selection.type != "document_page" or not provider.supports_vision:
        return []
    document_id, _, page = selection.id.partition(":")
    document = session.get(Document, document_id)
    if document is None or document.person_id != resolved.person_id or document.status != "ready":
        return []
    page_no = int(page) if page.isdigit() else 1
    if not 1 <= page_no <= max(1, document.page_count or 1):
        return []
    try:
        return [page_image(session, document, page_no)]
    except Exception:  # an unreadable page must not stop the conversation; the page text still goes along
        return []


def _ask_request(
    session: Session,
    registry: Registry,
    resolved: ResolvedTheaContext,
    thread: TheaThread,
    question: str,
    provider: HttpProvider,
):
    facts = collect_facts(session, registry, resolved)
    is_report = resolved.module == "labs" and resolved.ctx.screen == "report"
    if is_report and len(facts) <= 1:
        raise bad_request("lab_report_no_values", "No verified laboratory observations in this selection")
    request = persona.chat_request(
        lang=resolved.lang,
        facts=facts,
        history=history(session, thread),
        question=question,
        view_text=resolved.ctx.view_text,
        lab_report=is_report,
    )
    images = [] if is_report else _page_in_view(session, resolved, provider)
    if images:
        request = request.model_copy(update={"images": images})
    return facts, request


def _ask_context(
    resolved: ResolvedTheaContext, thread: TheaThread, question: str, request: AiRequest
) -> dict[str, object]:
    is_report = resolved.module == "labs" and resolved.ctx.screen == "report"
    context: dict[str, object] = {
        "thread_id": thread.id,
        "message_sha": message_hash(question),
        "data_version": resolved.data_version,
        "module": resolved.module,
        "lab_report": is_report,
    }
    if is_report:
        # The confirmed package must have exactly the report scope AND
        # current fact/history block used by the guard when sending it.
        context.update(
            {
                "screen": resolved.ctx.screen,
                "range": resolved.ctx.range.model_dump(mode="json", by_alias=True) if resolved.ctx.range else None,
                "codes": sorted({ref.id for ref in resolved.ctx.entities if ref.type == "observation_code"}),
                "report_request_sha": message_hash(request.model_dump_json()),
            }
        )
    return context


@router.post("/ask/preview", response_model=TheaAskPreview, status_code=status.HTTP_201_CREATED)
def ask_preview(body: TheaAskRequest, user: CurrentUser, session: SessionDep, registry: RegistryDep) -> TheaAskPreview:
    """Egress preview of a chat turn: exact package (messages, facts, provider, model, bytes)."""
    resolved, provider, thread = _ask_setup(session, user, registry, body)
    _facts, request = _ask_request(session, registry, resolved, thread, body.message.strip(), provider)
    try:
        row = egress.create_preview(
            session,
            provider=provider,
            request=request,
            purpose="thea.ask",
            person_id=resolved.person_id,
            user_id=user.id,
            # "cover" is stored for later follow-ups but not compared on confirm (a page image is rendered again)
            context={**_ask_context(resolved, thread, body.message.strip(), request), "cover": cover_of(request)},
        )
    except ProviderError as exc:
        raise bad_request(f"ai_{exc.code}", exc.message) from exc
    covered = is_covered(session, row, request, thread_id=thread.id)
    if covered:
        row.context_json = {**row.context_json, "covered": True}  # audit: went out without the dialog
    session.commit()
    return TheaAskPreview(preview=egress.preview_read(session, row, covered=covered), thread_id=thread.id)


@router.post("/ask", response_class=StreamingResponse, responses={200: {"content": {"text/event-stream": {}}}})
def ask(
    body: TheaAskBody, request: Request, user: CurrentUser, session: SessionDep, registry: RegistryDep
) -> StreamingResponse:
    """A chat turn as SSE. Cloud: ``previewId`` + ``previewSha256`` are required; the stored package is sent."""
    question = body.message.strip()
    resolved, provider, thread = _ask_setup(session, user, registry, body)
    facts, ai_request = _ask_request(session, registry, resolved, thread, question, provider)
    egress_id = None
    if body.preview_id:
        row = egress.confirm(
            session,
            preview_id=body.preview_id,
            sha256=body.preview_sha256 or "",
            user_id=user.id,
            purpose="thea.ask",
            person_id=resolved.person_id,
            context=_ask_context(resolved, thread, question, ai_request),
        )
        egress_id = row.id
    elif not provider.is_local:
        raise PreviewRequiredError("Cloud answers need the egress preview first")
    session.add(TheaMessage(thread_id=thread.id, role="user", text=question, status="done"))
    if not thread.title:
        thread.title = question[:120]
    session.commit()
    run_id = new_id()
    cancel = register_run(run_id)
    run = AskRun(
        run_id=run_id,
        user_id=user.id,
        person_id=resolved.person_id,
        thread_id=thread.id,
        question=question,
        lang=resolved.lang,
        facts=facts,
        request=ai_request,
        provider_config_id=provider.id or "",
        egress_id=egress_id,
        local=provider.is_local,
        catalog_dir=session_settings(session).catalog_dir,
        target=card_target(resolved.selection, resolved.entities),
    )
    return StreamingResponse(
        stream(request.app.state.db, run, cancel),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.post("/ask/{run_id}/cancel", response_model=OkResponse)
def cancel_ask(run_id: str, _user: CurrentUser) -> OkResponse:
    return OkResponse(ok=cancel_run(run_id))


# --- threads -----------------------------------------------------------------------------------
def _thread_read(session: Session, thread: TheaThread) -> TheaThreadRead:
    data = TheaThreadRead.model_validate(thread)
    data.message_count = (
        session.scalar(select(func.count()).select_from(TheaMessage).where(TheaMessage.thread_id == thread.id)) or 0
    )
    return data


def _own_thread(session: Session, user: User, thread_id: str) -> TheaThread:
    thread = session.get(TheaThread, thread_id)
    if thread is None or thread.user_id != user.id:
        raise not_found("thread")
    if thread.subject_person_id:
        require_person_access(session, user, thread.subject_person_id)
    return thread


@router.get("/threads", response_model=list[TheaThreadRead])
def list_threads(user: CurrentUser, session: SessionDep, person_id: str | None = None) -> list[TheaThreadRead]:
    if person_id:
        require_person_access(session, user, person_id)
    person_filter = (
        TheaThread.subject_person_id.is_(None) if person_id is None else TheaThread.subject_person_id == person_id
    )
    rows = session.scalars(
        select(TheaThread)
        .where(TheaThread.user_id == user.id, person_filter)
        .order_by(TheaThread.archived, TheaThread.updated_at.desc())
        .limit(50)
    )
    return [_thread_read(session, t) for t in rows]


@router.post("/threads", response_model=TheaThreadRead, status_code=status.HTTP_201_CREATED)
def new_thread(body: TheaThreadCreate, user: CurrentUser, session: SessionDep) -> TheaThreadRead:
    """ "Neues Gespräch": archive the open thread of this person and start a new one."""
    if body.person_id:
        require_person_access(session, user, body.person_id)
    person_filter = (
        TheaThread.subject_person_id.is_(None)
        if body.person_id is None
        else TheaThread.subject_person_id == body.person_id
    )
    for open_thread in session.scalars(
        select(TheaThread).where(TheaThread.user_id == user.id, person_filter, TheaThread.archived.is_(False))
    ):
        open_thread.archived = True
    thread = TheaThread(user_id=user.id, subject_person_id=body.person_id)
    session.add(thread)
    session.commit()
    return _thread_read(session, thread)


@router.get("/threads/{thread_id}", response_model=TheaThreadDetail)
def get_thread(thread_id: str, user: CurrentUser, session: SessionDep) -> TheaThreadDetail:
    thread = _own_thread(session, user, thread_id)
    messages = session.scalars(
        select(TheaMessage).where(TheaMessage.thread_id == thread.id).order_by(TheaMessage.created_at)
    ).all()
    card_ids = [m.card_id for m in messages if m.card_id]
    cards = {c.id: c for c in session.scalars(select(TheaCard).where(TheaCard.id.in_(card_ids)))} if card_ids else {}
    out: list[TheaMessageRead] = []
    for message in messages:
        data = TheaMessageRead.model_validate(message)
        if message.card_id and message.card_id in cards:
            data.card = TheaCardRead.model_validate(cards[message.card_id])
        out.append(data)
    return TheaThreadDetail(thread=_thread_read(session, thread), messages=out)


# --- cards -------------------------------------------------------------------------------------
def _own_card(session: Session, user: User, card_id: str, *, write: bool) -> TheaCard:
    card = session.get(TheaCard, card_id)
    if card is None or card.user_id != user.id:
        raise not_found("card")
    require_person_access(session, user, card.subject_person_id, write=write)
    return card


@router.get("/cards", response_model=list[TheaCardRead])
def list_cards(
    user: CurrentUser,
    session: SessionDep,
    person_id: str | None = None,
    status_: str | None = Query(None, alias="status"),
) -> list[TheaCardRead]:
    query = select(TheaCard).where(TheaCard.user_id == user.id)
    if person_id:
        require_person_access(session, user, person_id)
        query = query.where(TheaCard.subject_person_id == person_id)
    if status_:
        query = query.where(TheaCard.status == status_)
    return [
        TheaCardRead.model_validate(c) for c in session.scalars(query.order_by(TheaCard.created_at.desc()).limit(100))
    ]


@router.post("/cards", response_model=TheaCardRead, status_code=status.HTTP_201_CREATED)
def create_card(body: TheaCardCreate, user: CurrentUser, session: SessionDep) -> TheaCardRead:
    """A proposal from a statement action ("Erinnerung/Arztfrage vorschlagen"). Nothing is written yet."""
    require_person_access(session, user, body.person_id, write=True)
    card = TheaCard(
        user_id=user.id,
        subject_person_id=body.person_id,
        thread_id=body.thread_id,
        kind=body.kind,
        title=body.title.strip(),
        details=body.details,
        due_at=body.due_at,
        statement_id=body.statement_id,
    )
    session.add(card)
    session.commit()
    return TheaCardRead.model_validate(card)


@router.post("/cards/{card_id}/apply", response_model=TheaCardRead)
def apply_card_endpoint(card_id: str, body: TheaCardDecision, user: CurrentUser, session: SessionDep) -> TheaCardRead:
    """ "Übernehmen": creates the reminder or the ``arztfrage`` note (human click only)."""
    card = _own_card(session, user, card_id, write=True)
    try:
        stale_check(card, body.person_id)
    except ApiError:
        session.commit()
        raise
    apply_card(session, user, card)
    session.commit()
    return TheaCardRead.model_validate(card)


@router.post("/cards/{card_id}/discard", response_model=TheaCardRead)
def discard_card(card_id: str, body: TheaCardDecision, user: CurrentUser, session: SessionDep) -> TheaCardRead:
    card = _own_card(session, user, card_id, write=False)
    if card.status == "offen":
        card.status = "verworfen"
        session.commit()
    return TheaCardRead.model_validate(card)
