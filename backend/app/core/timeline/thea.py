"""Rule statements for the timeline (module ``timeline``): counts in the visible range, span, selection.

Counters and titles only. Sources are the entries themselves (``entry`` -> the event's entity reference).
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime, time, timedelta

from sqlalchemy.orm import Session

from app.core.thea.contract import ResolvedTheaContext, TheaEntityRef, TheaFact, TheaSource, TheaStatement, statement_id
from app.core.timeline.contract import TimelineEvent
from app.i18n import format_date, translator
from app.plugins import registry_of

t = translator("app.core.timeline")
MODULE = "timeline"


def _bounds(ctx: ResolvedTheaContext) -> tuple[datetime | None, datetime | None]:
    if ctx.ctx.range is None:
        return None, None
    start = datetime.combine(ctx.ctx.range.from_, time.min, tzinfo=UTC) if ctx.ctx.range.from_ else None
    end = datetime.combine(ctx.ctx.range.to, time.min, tzinfo=UTC) + timedelta(days=1) if ctx.ctx.range.to else None
    return start, end


def _events(ctx: ResolvedTheaContext, session: Session, person_ids: list[str]) -> list[TimelineEvent]:
    from app.core.timeline.api import collect_events

    start, end = _bounds(ctx)
    return collect_events(session, registry_of(session), person_ids, start, end, lang=ctx.lang)


def _sources(events: list[TimelineEvent], lang: str, first_id: int = 1) -> list[TheaSource]:
    out: list[TheaSource] = []
    for event in events:
        if event.ref is None:
            continue
        label = f"{event.title} {format_date(event.at, lang)}"
        ref = TheaEntityRef(type=event.ref.type, id=event.ref.id, label=label)
        out.append(TheaSource(id=f"Q{first_id + len(out)}", kind="entry", ref=ref))
        if len(out) >= 3:
            break
    return out


def _module_label(module: str, lang: str) -> str:
    label = t(f"modules.{module}", lang)
    return module if label == f"modules.{module}" else label


class TimelineThea:
    module = MODULE

    def statements(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        lang = ctx.lang
        if ctx.person is None:
            events = _events(ctx, session, ctx.person_ids)
            if not events:
                return []
            persons = len({e.person_id for e in events})
            return [
                TheaStatement(
                    id=statement_id("hinweis", MODULE, ["family", str(len(events)), str(persons)], ctx.data_version),
                    kind="hinweis",
                    text=t("thea.family", lang, count=len(events), persons=persons),
                )
            ]
        events = _events(ctx, session, [ctx.person.id])
        if not events:
            return [
                TheaStatement(
                    id=statement_id("hinweis", MODULE, ["empty"], ctx.data_version),
                    kind="hinweis",
                    text=t("thea.empty", lang),
                )
            ]
        out: list[TheaStatement] = []
        by_module = Counter(e.module for e in events)
        top, top_count = by_module.most_common(1)[0]
        key = "thea.range" if ctx.ctx.range is not None else "thea.total"
        sources = _sources(events, lang)
        text = t(key, lang, count=len(events))
        if len(by_module) > 1:
            text += " " + t("thea.top", lang, count=top_count, module=_module_label(top, lang))
        kind = "fakt" if sources else "hinweis"
        out.append(
            TheaStatement(
                id=statement_id(kind, MODULE, ["count", str(len(events)), top], ctx.data_version),
                kind=kind,
                text=text,
                sources=sources,
            )
        )
        if len(events) > 1:
            first, last = events[-1], events[0]
            span_sources = _sources([first], lang) + _sources([last], lang, first_id=2)
            if len(span_sources) == 2:
                out.append(
                    TheaStatement(
                        id=statement_id("fakt", MODULE, ["span", first.id, last.id], ctx.data_version),
                        kind="fakt",
                        text=t("thea.span", lang, first=format_date(first.at, lang), last=format_date(last.at, lang)),
                        sources=span_sources,
                    )
                )
        if ctx.selection is not None:
            chosen = next(
                (e for e in events if e.ref and e.ref.type == ctx.selection.type and e.ref.id == ctx.selection.id), None
            )
            if chosen is not None:
                out.append(
                    TheaStatement(
                        id=statement_id("fakt", MODULE, ["selection", chosen.id], ctx.data_version),
                        kind="fakt",
                        text=t("thea.selected", lang, title=chosen.title[:80], date=format_date(chosen.at, lang)),
                        sources=_sources([chosen], lang),
                        target=TheaEntityRef(type=ctx.selection.type, id=ctx.selection.id, label=chosen.title),
                    )
                )
        return out

    def facts(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaFact]:
        if ctx.person is None:
            return []
        facts: list[TheaFact] = []
        for event in _events(ctx, session, [ctx.person.id])[:40]:
            if event.ref is None:
                continue
            index = len(facts) + 1
            ref = TheaEntityRef(type=event.ref.type, id=event.ref.id, label=event.title)
            source = TheaSource(id=f"Q{index}", kind="entry", ref=ref)
            facts.append(
                TheaFact(
                    id=f"Q{index}",
                    label=_module_label(event.module, ctx.lang),
                    value=event.title,
                    at=event.at,
                    source=source,
                )
            )
        return facts
