"""Daily digest via Apprise (ntfy, Gotify, Telegram, e-mail ... - plan.md §11).

Privacy defaults: the digest lists **titles only** ("Lina: U10 – fällig seit 01.12.2026"); reminder details
are added only when the admin opts in (``reminders.digest_details``). Nothing is sent when nothing is due.
Sending goes through :func:`send_apprise` (tests replace it); errors are stored without the URL.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.jobs.contract import JobContext
from app.core.persons.models import Person
from app.core.reminders.models import Reminder, ReminderChannel
from app.core.reminders.scheduling import cancel_scheduled, ensure_scheduled, next_local_time, prune_finished
from app.core.reminders.service import DIGEST_JOB, due_soon_days, wake_snoozed
from app.core.settings.service import get_setting, set_setting
from app.db import utcnow
from app.i18n import format_date, translator

log = logging.getLogger(__name__)
logging.getLogger("apprise").setLevel(logging.ERROR)  # apprise warnings can contain parts of the target URL
t = translator("app.core.reminders")
MAX_LINES = 30


class NotifyError(Exception):
    """Sending failed (message never contains the channel URL)."""


def send_apprise(urls: list[str], title: str, body: str) -> None:
    """Send one message to all URLs. Raises :class:`NotifyError` (no URL in the message)."""
    import apprise

    sender = apprise.Apprise()
    for url in urls:
        if not sender.add(url):
            raise NotifyError("invalid notification URL")
    if not sender.notify(title=title, body=body):
        raise NotifyError("the notification service did not accept the message")


def valid_apprise_url(url: str) -> bool:
    import apprise

    return bool(apprise.Apprise().add(url))


def mask_url(url: str) -> str:
    scheme, sep, _ = url.partition("://")
    return f"{scheme}://•••" if sep else "•••"


@dataclass
class DigestSettings:
    enabled: bool = False
    hour: int = 7
    details: bool = False


def digest_settings(session: Session) -> DigestSettings:
    hour = get_setting(session, "reminders.digest_hour", default=7)
    return DigestSettings(
        enabled=get_setting(session, "reminders.digest_enabled", default=False) is True,
        hour=hour if isinstance(hour, int) and 0 <= hour <= 23 else 7,
        details=get_setting(session, "reminders.digest_details", default=False) is True,
    )


def schedule_digest(session: Session) -> None:
    current = digest_settings(session)
    if current.enabled:
        job = ensure_scheduled(session, DIGEST_JOB, next_local_time(current.hour))
        job.run_after = next_local_time(current.hour)  # hour may have changed
    else:
        cancel_scheduled(session, DIGEST_JOB)


def build_digest(session: Session, *, details: bool, lang: str = "de") -> tuple[str, str, int]:
    """``(title, body, count)`` of open reminders that are overdue or due soon (all persons)."""
    now = utcnow()
    wake_snoozed(session, None, now)
    soon = now + timedelta(days=due_soon_days(session))
    names = dict(session.execute(select(Person.id, Person.display_name)).all())
    rows = list(
        session.scalars(
            select(Reminder).where(Reminder.status == "open", Reminder.due_at < soon).order_by(Reminder.due_at)
        )
    )
    overdue = [r for r in rows if r.due_at < now]
    upcoming = [r for r in rows if r.due_at >= now]

    def line(reminder: Reminder, key: str) -> str:
        text = t(
            key,
            lang,
            person=names.get(reminder.person_id, "?"),
            title=reminder.title,
            date=format_date(reminder.due_at, lang),
        )
        if details and reminder.details:
            text += f" – {reminder.details.strip()[:200]}"
        return f"• {text}"

    lines: list[str] = []
    if overdue:
        lines.append(t("digest.overdue", lang))
        lines.extend(line(r, "digest.line_overdue") for r in overdue[:MAX_LINES])
    if upcoming:
        if lines:
            lines.append("")
        lines.append(t("digest.upcoming", lang))
        lines.extend(line(r, "digest.line_due") for r in upcoming[:MAX_LINES])
    if len(rows) > 2 * MAX_LINES:
        lines.append(t("digest.more", lang))
    count = len(rows)
    title = t("digest.title.one" if count == 1 else "digest.title.other", lang, count=count)
    return title, "\n".join(lines), count


def enabled_urls(session: Session) -> list[str]:
    return [c.url for c in session.scalars(select(ReminderChannel).where(ReminderChannel.enabled.is_(True)))]


@dataclass
class PreparedDigest:
    title: str
    body: str
    count: int
    channels: list[ReminderChannel]


def _prepare_digest(session: Session, *, force: bool = False) -> PreparedDigest | dict[str, Any]:
    """Digest text and channels, or the result dict when there is nothing to send. Wakes snoozed reminders
    (unflushed changes): commit before :func:`_deliver_digest` so no write lock is held while channels are
    contacted."""
    lang = get_setting(session, "language", default="de")
    current = digest_settings(session)
    title, body, count = build_digest(session, details=current.details, lang=lang)
    channels = list(session.scalars(select(ReminderChannel).where(ReminderChannel.enabled.is_(True))))
    if not channels:
        return {"sent": False, "count": count, "reason": "no_channels"}
    if count == 0 and not force:
        return {"sent": False, "count": 0, "reason": "nothing_due"}
    if count == 0:
        title, body = t("digest.none_title", lang), t("digest.none", lang)
    return PreparedDigest(title=title, body=body, count=count, channels=channels)


def send_digest(session: Session, *, force: bool = False, commit: Callable[[], None] | None = None) -> dict[str, Any]:
    """Send the digest to every enabled channel. ``force`` sends a note even when nothing is due. ``commit``
    (job, endpoint) is called before the network sends, so they never run inside an open write transaction."""
    prepared = _prepare_digest(session, force=force)
    if isinstance(prepared, dict):
        return prepared
    if commit is not None:
        commit()
    return _deliver_digest(session, prepared)


def _deliver_digest(session: Session, prepared: PreparedDigest) -> dict[str, Any]:
    """Send a prepared digest; channel status and ``reminders.digest_last`` are written after it (caller commits)."""
    title, body, count, channels = prepared.title, prepared.body, prepared.count, prepared.channels
    errors = 0
    for channel in channels:
        try:
            send_apprise([channel.url], title, body)
            channel.last_sent_at, channel.last_error = utcnow(), None
        except Exception as exc:  # never store/log the URL
            errors += 1
            channel.last_error = (str(exc) if isinstance(exc, NotifyError) else type(exc).__name__)[:300]
    sent = errors < len(channels)
    set_setting(session, "reminders.digest_last", {"at": utcnow().isoformat(), "count": count, "sent": sent})
    log.info("Reminder digest: %d reminders, %d channels, %d errors", count, len(channels), errors)
    return {"sent": sent, "count": count, "reason": None if sent else "send_failed"}


def digest_job(ctx: JobContext) -> dict[str, Any] | None:
    session = ctx.session
    current = digest_settings(session)
    if not current.enabled:
        return {"skipped": "disabled"}
    try:
        return send_digest(session, commit=session.commit)
    finally:
        ensure_scheduled(session, DIGEST_JOB, next_local_time(current.hour, now=utcnow() + timedelta(minutes=1)))
        prune_finished(session, DIGEST_JOB, timedelta(days=14))
