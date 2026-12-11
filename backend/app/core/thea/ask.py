"""Chat turn with Thea (thea.md §4/§5/§9), streamed as SSE events ``status · delta · sources · warning · card ·
done · error``.

The model answer is generated completely first and checked by the guard before anything is shown (a boundary
violation must never flash up), then streamed in chunks. One correction round for local models; for cloud the
stored preview payload is the only thing that may be sent, so a remaining violation is replaced by the fixed
refusal sentence + an ``arztfrage`` card, and unverified numbers get a warning.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import threading
from collections.abc import Coroutine, Iterator
from dataclasses import dataclass
from typing import Any, TypeVar

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.ai import egress
from app.core.ai.contract import AiChatResult, AiMessage, AiRequest, LocalOnlyError, ProviderError
from app.core.ai.models import AiEgress, AiProviderConfig
from app.core.ai.service import build_provider, ensure_allowed
from app.core.thea import persona
from app.core.thea.contract import TheaFact, TheaSource
from app.core.thea.egress_cover import record_answer
from app.core.thea.guard import correction_text, get_guard, referenced_ids
from app.core.thea.models import TheaCard, TheaMessage, TheaThread
from app.core.thea.schemas import TheaCardRead
from app.db import Database, utcnow
from app.entities import ResolvedEntity

log = logging.getLogger(__name__)
T = TypeVar("T")
CHUNK = 48

_RUNS: dict[str, threading.Event] = {}
_LOCK = threading.Lock()


class AskCancelled(Exception):
    pass


def message_hash(text: str) -> str:
    return hashlib.sha256(text.strip().encode()).hexdigest()


def sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


def register_run(run_id: str) -> threading.Event:
    with _LOCK:
        event = threading.Event()
        _RUNS[run_id] = event
        return event


def cancel_run(run_id: str) -> bool:
    with _LOCK:
        event = _RUNS.get(run_id)
    if event is None:
        return False
    event.set()
    return True


def _finish_run(run_id: str) -> None:
    with _LOCK:
        _RUNS.pop(run_id, None)


def run_cancellable(coro: Coroutine[Any, Any, T], cancel: threading.Event) -> T:
    async def runner() -> T:
        task = asyncio.ensure_future(coro)
        while not task.done():
            if cancel.is_set():
                task.cancel()
                raise AskCancelled
            await asyncio.wait({task}, timeout=0.2)
        return task.result()

    return asyncio.run(runner())


def thread_for(session: Session, user_id: str, person_id: str | None, thread_id: str | None) -> TheaThread:
    """The requested thread (must belong to user + person) or the latest open one, else a new thread."""
    if thread_id:
        thread = session.get(TheaThread, thread_id)
        if thread is not None and thread.user_id == user_id and thread.subject_person_id == person_id:
            return thread
    person_filter = (
        TheaThread.subject_person_id.is_(None) if person_id is None else TheaThread.subject_person_id == person_id
    )
    thread = session.scalar(
        select(TheaThread)
        .where(TheaThread.user_id == user_id, person_filter, TheaThread.archived.is_(False))
        .order_by(TheaThread.updated_at.desc())
        .limit(1)
    )
    if thread is None:
        thread = TheaThread(user_id=user_id, subject_person_id=person_id)
        session.add(thread)
        session.flush()
    return thread


def history(session: Session, thread: TheaThread) -> list[AiMessage]:
    rows = session.scalars(
        select(TheaMessage)
        .where(TheaMessage.thread_id == thread.id, TheaMessage.status.in_(("done", "refused")))
        .order_by(TheaMessage.created_at.desc())
        .limit(persona.MAX_HISTORY)
    ).all()
    return [AiMessage(role="assistant" if r.role == "assistant" else "user", content=r.text) for r in reversed(rows)]


@dataclass
class AskRun:
    run_id: str
    user_id: str
    person_id: str | None
    thread_id: str
    question: str
    lang: str
    facts: list[TheaFact]
    request: AiRequest
    provider_config_id: str
    egress_id: str | None
    local: bool
    catalog_dir: Any = None
    # The record a card is about (see ``card_target``).
    target: ResolvedEntity | None = None


# The persona asks for this line when someone wants values entered: the app answers with the way to read them.
CAPTURE_MARKER = re.compile(r"\s*\[\[\s*AUSLESEN\s*\]\]\s*", re.IGNORECASE)
_QUESTIONS_HEAD = re.compile(
    r"^[\s*_#]*(?:fragen für (?:den|deinen|die|deine) (?:arzt|ärztin|arzttermin)|questions for (?:the|your) doctor)"
    r"[\s*_]*:?[\s*_]*$",
    re.IGNORECASE,
)
_QUESTION_ITEM = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+(.+?)\s*$")
_SOURCE_REF = re.compile(r"\s*\[Q\d+\]")
QUESTIONS_TITLE = {"de": "Fragen für den Arzt", "en": "Questions for the doctor"}
# What a reading can start from: an open document, or an examination with its photos (hearing test).
CAPTURE_TARGETS = ("document", "procedure")
CAPTURE_TITLE = {"de": "Werte auslesen", "en": "Read the values"}


def split_capture_marker(answer: str) -> tuple[str, bool]:
    """The answer without the marker line, and whether it asked for the way to read values."""
    if not CAPTURE_MARKER.search(answer):
        return answer, False
    return CAPTURE_MARKER.sub("\n", answer).strip(), True


def doctor_questions(answer: str) -> list[str]:
    """The list under "Fragen für den Arzt:" (source ids dropped: the note stands on its own)."""
    lines = answer.splitlines()
    for index, line in enumerate(lines):
        if not _QUESTIONS_HEAD.match(line):
            continue
        items: list[str] = []
        for follow in lines[index + 1 :]:
            item = _QUESTION_ITEM.match(follow)
            if item:
                items.append(_SOURCE_REF.sub("", item[1]).strip())
            elif follow.strip() or items:
                break
        return [item for item in items if item]
    return []


def card_target(selection: ResolvedEntity | None, entities: list[ResolvedEntity]) -> ResolvedEntity | None:
    """The record a card is about: the selection (a page stands for its document), else the only entity shown."""
    chosen = selection or (entities[0] if len(entities) == 1 else None)
    if chosen is not None and chosen.type == "document_page":
        document_id = chosen.id.split(":", 1)[0]
        chosen = next((e for e in entities if e.type == "document" and e.id == document_id), None)
    if chosen is None or chosen.type in ("person", "observation_code"):
        return None
    return chosen


def _proposal(run: AskRun, answer: str) -> TheaCard | None:
    """A card for what the answer offers: reading the values of the open document or examination (the page starts
    it in place; the person checks every value in the review), or the doctor's questions as a note attached to the
    record in view. Nothing is stored before the human's click."""
    if run.person_id is None:
        return None
    target = run.target
    _text, wants_capture = split_capture_marker(answer)
    lang = "en" if run.lang == "en" else "de"
    if wants_capture and target is not None and target.type in CAPTURE_TARGETS:
        kind, title, details = "erfassen", target.label or CAPTURE_TITLE[lang], None
    else:
        questions = doctor_questions(answer)
        if not questions:
            return None
        head = QUESTIONS_TITLE[lang]
        kind = "arztfrage"
        title = f"{head} – {target.label}" if target is not None and target.label else head
        details = "\n".join(f"- {question}" for question in questions)
    return TheaCard(
        user_id=run.user_id,
        subject_person_id=run.person_id,
        thread_id=run.thread_id,
        kind=kind,
        title=title[:300],
        details=details[:4000] if details else None,
        target_type=target.type if target is not None else None,
        target_id=target.id if target is not None else None,
        target_label=target.label[:300] if target is not None and target.label else None,
        target_url=target.url[:300] if target is not None and target.url else None,
    )


def _store(
    session: Session,
    run: AskRun,
    *,
    text: str,
    status: str,
    sources: list[TheaSource] | None = None,
    warnings: list[str] | None = None,
    card_id: str | None = None,
    model: str | None = None,
    error_code: str | None = None,
) -> TheaMessage:
    message = TheaMessage(
        thread_id=run.thread_id,
        role="assistant",
        text=text,
        status=status,
        sources_json=[s.model_dump(mode="json", by_alias=True) for s in sources or []],
        warnings_json=warnings or [],
        card_id=card_id,
        model=model,
        error_code=error_code,
    )
    session.add(message)
    thread = session.get(TheaThread, run.thread_id)
    if thread is not None:
        thread.updated_at = utcnow()
    session.flush()
    return message


def stream(db: Database, run: AskRun, cancel: threading.Event) -> Iterator[str]:
    lang = run.lang
    yield sse(
        "status", {"runId": run.run_id, "threadId": run.thread_id, "state": "thinking", "text": persona.ACKS[lang][0]}
    )
    guard = get_guard(run.catalog_dir)
    card: TheaCard | None = None
    try:
        with db.session() as session:
            config = session.get(AiProviderConfig, run.provider_config_id)
            if config is None:
                raise ProviderError("provider_missing", "Der KI-Anbieter ist nicht mehr eingerichtet.")
            provider = build_provider(session, config, purpose="thea", person_id=run.person_id)
            ensure_allowed(session, provider, run.person_id)
            if run.egress_id:
                row = session.get(AiEgress, run.egress_id)
                if row is None:
                    raise ProviderError("preview_stale", "Die Vorschau ist abgelaufen.")
                result = run_cancellable(egress.send(session, row), cancel)
            else:
                result = run_cancellable(provider.run(run.request), cancel)
            session.commit()
            if not isinstance(result, AiChatResult):
                raise ProviderError("no_text", "Das Modell hat keine Textantwort geliefert.")
            answer, model = result.text, result.model
            outcome = guard.check(answer, facts=run.facts, question=run.question)
            if not outcome.ok and run.local:
                yield sse("status", {"state": "thinking", "text": persona.CHECKING[lang]})
                retry = run.request.model_copy(
                    update={
                        "messages": [
                            *run.request.messages,
                            AiMessage(role="assistant", content=answer),
                            AiMessage(role="user", content=correction_text(outcome, lang)),
                        ]
                    }
                )
                second = run_cancellable(provider.run(retry), cancel)
                session.commit()
                if isinstance(second, AiChatResult):
                    answer = second.text
                    outcome = guard.check(answer, facts=run.facts, question=run.question)
            status = "done"
            warnings: list[str] = []
            if outcome.boundary:
                answer, status = persona.REFUSAL[lang], "refused"
                if run.person_id:
                    card = TheaCard(
                        user_id=run.user_id,
                        subject_person_id=run.person_id,
                        thread_id=run.thread_id,
                        kind="arztfrage",
                        title=run.question[:300],
                    )
                    session.add(card)
                    session.flush()
            else:
                warnings += [persona.NUMBER_WARNING[lang].format(number=i.detail) for i in outcome.numbers]
                warnings += [persona.REF_WARNING[lang].format(ref=i.detail) for i in outcome.refs]
                card = _proposal(run, answer)
                if card is not None:
                    session.add(card)
                    session.flush()
                answer = split_capture_marker(answer)[0]
            by_id = {f.id: f for f in run.facts}
            sources = [by_id[i].source for i in referenced_ids(answer) if i in by_id] if status == "done" else []
            message = _store(
                session,
                run,
                text=answer,
                status=status,
                sources=sources,
                warnings=list(dict.fromkeys(warnings)),
                card_id=card.id if card else None,
                model=model,
            )
            sent = session.get(AiEgress, run.egress_id) if run.egress_id else None
            if sent is not None:
                record_answer(sent, answer)  # a follow-up may carry it without a new preview
            card_data = TheaCardRead.model_validate(card).model_dump(mode="json", by_alias=True) if card else None
            session.commit()
            message_id = message.id
    except AskCancelled:
        with db.session() as session:
            _store(session, run, text="", status="cancelled")
            session.commit()
        yield sse("done", {"status": "cancelled", "threadId": run.thread_id})
        _finish_run(run.run_id)
        return
    except LocalOnlyError as exc:
        yield sse(
            "error",
            {
                "code": "local_only",
                "message": str(exc.detail.get("message", "")) if isinstance(exc.detail, dict) else "",
            },
        )
        _finish_run(run.run_id)
        return
    except ProviderError as exc:
        with db.session() as session:
            _store(session, run, text="", status="error", error_code=exc.code)
            session.commit()
        yield sse("error", {"code": exc.code, "message": exc.message})
        _finish_run(run.run_id)
        return
    except Exception as exc:  # never leak details into the stream
        log.exception("Thea ask failed (%s)", type(exc).__name__)
        yield sse("error", {"code": "internal_error", "message": "Thea konnte nicht antworten."})
        _finish_run(run.run_id)
        return
    yield sse("status", {"state": "speaking"})
    for start in range(0, len(answer), CHUNK):
        if cancel.is_set():
            break
        yield sse("delta", {"text": answer[start : start + CHUNK]})
    yield sse("sources", [s.model_dump(mode="json", by_alias=True) for s in sources])
    for warning in dict.fromkeys(warnings):
        yield sse("warning", {"text": warning})
    if card_data:
        yield sse("card", card_data)
    yield sse("done", {"status": status, "messageId": message_id, "threadId": run.thread_id})
    _finish_run(run.run_id)
