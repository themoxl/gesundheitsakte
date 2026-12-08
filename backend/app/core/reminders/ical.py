"""iCal feed of open reminders: ``GET /api/v1/reminders/calendar.ics`` (plan.md §11).

Calendar apps cannot log in, so the feed is authenticated by an **API token with scope ``calendar``**:

* ``Authorization: Bearer ga_…`` (scripts),
* HTTP Basic with the token as password (``https://kalender:ga_…@host/api/v1/reminders/calendar.ics`` -
  Apple Calendar, Thunderbird, DAVx5/ICSx5),
* ``?token=ga_…`` as last resort (the token then appears in proxy/access logs - prefer Basic).

A token bound to a person shows that person's reminders; an unbound token (admins only) shows everyone.
A member's token stops working as soon as the member loses access to the person.
Events are all-day entries: open reminders on their due date, snoozed ones on the snooze date. The summary
is the title (optionally prefixed with the person's name); details only with ``reminders.ical_details``.
"""

from __future__ import annotations

import base64
import binascii
from datetime import datetime, timedelta

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth.deps import require_person_access, require_token_owner
from app.core.auth.models import ApiToken
from app.core.auth.service import verify_api_token
from app.core.persons.models import Person
from app.core.reminders.models import Reminder
from app.core.settings.service import get_setting
from app.db import SessionDep, utcnow
from app.errors import ApiError
from app.i18n import DISPLAY_TZ

SCOPE = "calendar"


def _raw_token(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    scheme, _, value = header.partition(" ")
    if scheme.lower() == "bearer" and value.strip():
        return value.strip()
    if scheme.lower() == "basic" and value.strip():
        try:
            decoded = base64.b64decode(value.strip(), validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError):
            return None
        return decoded.partition(":")[2] or None
    return request.query_params.get("token") or None


def calendar_token(request: Request, session: SessionDep) -> ApiToken:
    """Dependency: valid, unrevoked token with scope ``calendar`` (or ``*``)."""
    raw = _raw_token(request)
    if not raw:
        error = ApiError(401, "token_required", "Calendar token required")
        error.headers = {"WWW-Authenticate": 'Basic realm="Gesundheitsakte"'}
        raise error
    token = verify_api_token(session, raw)
    if token is None:
        raise ApiError(401, "invalid_token", "Invalid or revoked token")
    if SCOPE not in token.scopes and "*" not in token.scopes:
        raise ApiError(403, "insufficient_scope", "Token lacks scope 'calendar'")
    token.last_used_at = utcnow()
    session.commit()
    return token


def token_person_ids(session: Session, token: ApiToken) -> list[str]:
    """Persons visible through ``token`` (re-checks the creator's current access)."""
    creator = require_token_owner(session, token)
    if token.person_id is not None:
        require_person_access(session, creator, token.person_id)
        return [token.person_id]
    if not creator.is_admin:
        raise ApiError(403, "admin_required", "Tokens without person need an admin owner")
    return list(session.scalars(select(Person.id)))


def build_calendar(session: Session, person_ids: list[str], *, now: datetime | None = None) -> bytes:
    from icalendar import Calendar, Event

    now = now or utcnow()
    with_names = get_setting(session, "reminders.ical_person_names", default=True) is not False
    with_details = get_setting(session, "reminders.ical_details", default=False) is True
    names = dict(session.execute(select(Person.id, Person.display_name).where(Person.id.in_(person_ids))).all())
    calendar = Calendar()
    calendar.add("prodid", "-//Gesundheitsakte//Erinnerungen//DE")
    calendar.add("version", "2.0")
    calendar.add("calscale", "GREGORIAN")
    calendar.add("method", "PUBLISH")
    calendar.add("x-wr-calname", "Gesundheitsakte")
    calendar.add("x-wr-timezone", "Europe/Berlin")
    calendar.add("refresh-interval;value=duration", "PT6H")
    calendar.add("x-published-ttl", "PT6H")
    rows = session.scalars(
        select(Reminder)
        .where(Reminder.person_id.in_(person_ids), Reminder.status.in_(("open", "snoozed")))
        .order_by(Reminder.due_at)
    )
    for reminder in rows:
        when = reminder.snoozed_until if reminder.status == "snoozed" and reminder.snoozed_until else reminder.due_at
        day = when.astimezone(DISPLAY_TZ).date()
        event = Event()
        event.add("uid", f"{reminder.id}@gesundheitsakte")
        event.add("dtstamp", now)
        event.add("last-modified", reminder.updated_at)
        event.add("dtstart", day)
        event.add("dtend", day + timedelta(days=1))
        prefix = f"{names.get(reminder.person_id, '')}: " if with_names and names.get(reminder.person_id) else ""
        event.add("summary", f"{prefix}{reminder.title}")
        if with_details and reminder.details:
            event.add("description", reminder.details)
        event.add("categories", ["Gesundheitsakte"])
        event.add("transp", "TRANSPARENT")
        calendar.add_component(event)
    return calendar.to_ical()
