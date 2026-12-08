"""Rule statements for the reminders page (module ``reminders``): overdue, due soon, next one.

Reminders are the source of due dates (thea.md §7) - Thea refers to them and never duplicates them.
Person screens cite the reminders as sources; the family screen shows counters only.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.reminders.models import Reminder
from app.core.reminders.service import due_soon_days
from app.core.thea.contract import (
    ResolvedTheaContext,
    TheaAction,
    TheaEntityRef,
    TheaFact,
    TheaSource,
    TheaStatement,
    statement_id,
)
from app.db import utcnow
from app.i18n import format_date, translator

t = translator("app.core.reminders")
MODULE = "reminders"


def _ref(reminder: Reminder, lang: str) -> TheaEntityRef:
    return TheaEntityRef(
        type="reminder", id=reminder.id, label=f"{reminder.title} {format_date(reminder.due_at, lang)}"
    )


def _sources(rows: list[Reminder], lang: str) -> list[TheaSource]:
    return [TheaSource(id=f"Q{i}", kind="entry", ref=_ref(r, lang)) for i, r in enumerate(rows[:5], start=1)]


def _plural(key: str, count: int) -> str:
    return f"{key}.one" if count == 1 else f"{key}.other"


class ReminderThea:
    module = MODULE

    def _open(self, ctx: ResolvedTheaContext, session: Session) -> list[Reminder]:
        ids = [ctx.person_id] if ctx.person_id else ctx.person_ids
        if not ids:
            return []
        return list(
            session.scalars(
                select(Reminder).where(Reminder.person_id.in_(ids), Reminder.status == "open").order_by(Reminder.due_at)
            )
        )

    def statements(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        lang = ctx.lang
        now = ctx.now or utcnow()
        days = due_soon_days(session)
        rows = self._open(ctx, session)
        overdue = [r for r in rows if r.due_at < now]
        soon = [r for r in rows if now <= r.due_at < now + timedelta(days=days)]
        family = ctx.person is None
        out: list[TheaStatement] = []
        if overdue:
            if family:
                out.append(
                    TheaStatement(
                        id=statement_id("hinweis", MODULE, ["overdue", str(len(overdue))], ctx.data_version),
                        kind="hinweis",
                        tone="beachten",
                        text=t(_plural("thea.family_overdue", len(overdue)), lang, count=len(overdue)),
                    )
                )
            else:
                oldest = overdue[0]
                out.append(
                    TheaStatement(
                        id=statement_id("erinnerung", MODULE, ["overdue", *[r.id for r in overdue]], ctx.data_version),
                        kind="erinnerung",
                        tone="beachten",
                        text=t(
                            _plural("thea.overdue", len(overdue)),
                            lang,
                            count=len(overdue),
                            title=oldest.title[:60],
                            date=format_date(oldest.due_at, lang),
                        ),
                        sources=_sources(overdue, lang),
                        target=_ref(oldest, lang),
                        actions=[TheaAction(kind="zeigen", label=t("thea.show", lang), target=_ref(oldest, lang))],
                    )
                )
        if soon:
            if family:
                out.append(
                    TheaStatement(
                        id=statement_id("hinweis", MODULE, ["soon", str(len(soon))], ctx.data_version),
                        kind="hinweis",
                        text=t(_plural("thea.family_soon", len(soon)), lang, count=len(soon), days=days),
                    )
                )
            else:
                first = soon[0]
                out.append(
                    TheaStatement(
                        id=statement_id("erinnerung", MODULE, ["soon", *[r.id for r in soon]], ctx.data_version),
                        kind="erinnerung",
                        text=t(
                            _plural("thea.soon", len(soon)),
                            lang,
                            count=len(soon),
                            days=days,
                            title=first.title[:60],
                            date=format_date(first.due_at, lang),
                        ),
                        sources=_sources(soon, lang),
                        target=_ref(first, lang),
                    )
                )
        if not overdue and not soon and not family:
            upcoming = [r for r in rows if r.due_at >= now]
            if upcoming:
                nxt = upcoming[0]
                out.append(
                    TheaStatement(
                        id=statement_id("erinnerung", MODULE, ["next", nxt.id], ctx.data_version),
                        kind="erinnerung",
                        text=t("thea.next", lang, title=nxt.title[:60], date=format_date(nxt.due_at, lang)),
                        sources=_sources([nxt], lang),
                        target=_ref(nxt, lang),
                    )
                )
            else:
                out.append(
                    TheaStatement(
                        id=statement_id("hinweis", MODULE, ["none"], ctx.data_version),
                        kind="hinweis",
                        text=t("thea.none", lang),
                    )
                )
        return out

    def facts(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaFact]:
        if ctx.person is None:
            return []
        facts: list[TheaFact] = []
        for index, reminder in enumerate(self._open(ctx, session)[:20], start=1):
            source = TheaSource(id=f"Q{index}", kind="entry", ref=_ref(reminder, ctx.lang))
            facts.append(
                TheaFact(
                    id=f"Q{index}",
                    label=t("thea.reminder", ctx.lang),
                    value=reminder.title,
                    at=reminder.due_at,
                    source=source,
                )
            )
        return facts
