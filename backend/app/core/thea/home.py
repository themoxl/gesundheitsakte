"""Rule statements for the start page (module ``home``): counters only, no values (thea.md §7)."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.capture.models import Capture
from app.core.reminders.models import Reminder
from app.core.thea.contract import ResolvedTheaContext, TheaFact, TheaStatement, statement_id
from app.db import utcnow
from app.i18n import translator

t = translator("app.core.thea")


class HomeTheaProvider:
    module = "home"

    def statements(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        if not ctx.person_ids:
            return []
        now = ctx.now or utcnow()
        out: list[TheaStatement] = []
        due = (
            session.scalar(
                select(func.count())
                .select_from(Reminder)
                .where(
                    Reminder.person_id.in_(ctx.person_ids),
                    Reminder.status == "open",
                    Reminder.due_at < now + timedelta(days=7),
                )
            )
            or 0
        )
        if due:
            key = "home.reminders_due.one" if due == 1 else "home.reminders_due.other"
            out.append(
                TheaStatement(
                    id=statement_id("hinweis", "home", ["reminders_due", str(due)], ctx.data_version),
                    kind="hinweis",
                    text=t(key, ctx.lang, count=due),
                    module="home",
                )
            )
        review = (
            session.scalar(
                select(func.count())
                .select_from(Capture)
                .where(Capture.person_id.in_(ctx.person_ids), Capture.status == "review")
            )
            or 0
        )
        if review:
            key = "home.captures_review.one" if review == 1 else "home.captures_review.other"
            out.append(
                TheaStatement(
                    id=statement_id("hinweis", "home", ["captures_review", str(review)], ctx.data_version),
                    kind="hinweis",
                    text=t(key, ctx.lang, count=review),
                    module="home",
                )
            )
        return out

    def facts(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaFact]:
        return []  # family screen: no person values (thea.md §4 "Isolation")
