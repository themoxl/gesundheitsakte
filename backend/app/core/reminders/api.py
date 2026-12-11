from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response, status
from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.auth import AdminUser, CurrentUser, WritablePerson, accessible_person_ids, require_person_access
from app.core.auth.models import ApiToken, User
from app.core.auth.service import create_api_token
from app.core.notes.api import resolve_target
from app.core.reminders import ical, notify
from app.core.reminders.models import Reminder, ReminderChannel
from app.core.reminders.scheduling import next_run
from app.core.reminders.service import (
    DIGEST_JOB,
    SYNC_JOB,
    complete,
    due_soon_days,
    reminder_counts,
    sync_all,
    sync_reminders,
    validate_rrule,
    wake_snoozed,
)
from app.core.settings.service import get_setting, set_setting
from app.db import SessionDep, new_id, utcnow
from app.deps import RegistryDep
from app.errors import bad_request, not_found
from app.schemas import ApiModel, EntityRef, Page

router = APIRouter()

ReminderStatus = Literal["open", "done", "snoozed", "dismissed"]
ReminderView = Literal["open", "due_soon", "overdue", "snoozed", "done", "dismissed", "active", "all"]


class ReminderRead(ApiModel):
    id: str
    person_id: str
    source_module: str
    key: str
    origin: str
    target_type: str | None
    target_id: str | None
    title: str
    details: str | None
    due_at: datetime
    rrule: str | None
    status: ReminderStatus
    snoozed_until: datetime | None
    done_at: datetime | None
    created_at: datetime


class ReminderCreate(ApiModel):
    person_id: str
    title: str = Field(min_length=1, max_length=300)
    due_at: datetime
    details: str | None = Field(default=None, max_length=4000)
    rrule: str | None = Field(default=None, max_length=300)
    target: EntityRef | None = None


class ReminderUpdate(ApiModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    due_at: datetime | None = None
    details: str | None = Field(default=None, max_length=4000)
    rrule: str | None = Field(default=None, max_length=300)


class ReminderStatusUpdate(ApiModel):
    status: ReminderStatus
    snoozed_until: datetime | None = Field(default=None, description="Required for status 'snoozed'")


class ReminderStatusResult(ReminderRead):
    next: ReminderRead | None = None  # next occurrence of a repeating manual reminder


class SyncResult(ApiModel):
    created: int


class SyncAllResult(ApiModel):
    persons: int
    created: int


class ReminderCounts(ApiModel):
    open: int
    due_soon: int
    overdue: int
    snoozed: int
    done: int
    dismissed: int
    due_soon_days: int


class NotifySettings(ApiModel):
    digest_enabled: bool
    digest_hour: int
    digest_details: bool
    due_soon_days: int
    ical_person_names: bool
    ical_details: bool
    last_digest: dict[str, Any] | None
    next_digest: datetime | None
    last_sync: dict[str, Any] | None
    next_sync: datetime | None


class NotifySettingsUpdate(ApiModel):
    digest_enabled: bool | None = None
    digest_hour: int | None = Field(default=None, ge=0, le=23)
    digest_details: bool | None = None
    due_soon_days: int | None = Field(default=None, ge=1, le=365)
    ical_person_names: bool | None = None
    ical_details: bool | None = None


class ChannelRead(ApiModel):
    id: str
    label: str
    url_masked: str
    enabled: bool
    last_sent_at: datetime | None
    last_error: str | None
    created_at: datetime


class ChannelCreate(ApiModel):
    label: str = Field(default="", max_length=120)
    url: str = Field(min_length=4, max_length=2000)
    enabled: bool = True


class ChannelUpdate(ApiModel):
    label: str | None = Field(default=None, max_length=120)
    url: str | None = Field(default=None, min_length=4, max_length=2000)
    enabled: bool | None = None


class SendResult(ApiModel):
    sent: bool
    count: int = 0
    reason: str | None = None
    error: str | None = None


class DigestPreview(ApiModel):
    title: str
    body: str
    count: int


class CalendarTokenCreate(ApiModel):
    name: str = Field(default="Kalender", min_length=1, max_length=120)
    person_id: str | None = None


class CalendarTokenRead(ApiModel):
    id: str
    name: str
    token_prefix: str
    person_id: str | None
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None


class CalendarTokenCreated(CalendarTokenRead):
    token: str  # shown exactly once
    feed_path: str  # "/api/v1/reminders/calendar.ics"


# --- helpers ---------------------------------------------------------------------------------------
def _scope_ids(session: Session, user: User, person_id: str | None) -> list[str] | None:
    if person_id is not None:
        require_person_access(session, user, person_id)
        return [person_id]
    ids = accessible_person_ids(session, user)
    return None if ids is None else sorted(ids)


def _get(session: Session, user: User, reminder_id: str, *, write: bool) -> Reminder:
    reminder = session.get(Reminder, reminder_id)
    if reminder is None:
        raise not_found("reminder")
    require_person_access(session, user, reminder.person_id, write=write)
    return reminder


def _channel_read(channel: ReminderChannel) -> ChannelRead:
    return ChannelRead(
        id=channel.id,
        label=channel.label,
        url_masked=notify.mask_url(channel.url),
        enabled=channel.enabled,
        last_sent_at=channel.last_sent_at,
        last_error=channel.last_error,
        created_at=channel.created_at,
    )


def _notify_settings(session: Session) -> NotifySettings:
    digest = notify.digest_settings(session)
    last_digest = get_setting(session, "reminders.digest_last", default=None)
    last_sync = get_setting(session, "reminders.last_sync", default=None)
    return NotifySettings(
        digest_enabled=digest.enabled,
        digest_hour=digest.hour,
        digest_details=digest.details,
        due_soon_days=due_soon_days(session),
        ical_person_names=get_setting(session, "reminders.ical_person_names", default=True) is not False,
        ical_details=get_setting(session, "reminders.ical_details", default=False) is True,
        last_digest=last_digest if isinstance(last_digest, dict) else None,
        next_digest=next_run(session, DIGEST_JOB),
        last_sync=last_sync if isinstance(last_sync, dict) else None,
        next_sync=next_run(session, SYNC_JOB),
    )


# --- list / counts ---------------------------------------------------------------------------------
@router.get("", response_model=Page[ReminderRead])
def list_reminders(
    user: CurrentUser,
    session: SessionDep,
    person_id: str | None = None,
    status: ReminderStatus | None = None,
    view: ReminderView | None = Query(
        None, description="open | due_soon | overdue | snoozed | done | dismissed | active | all"
    ),
    due_before: datetime | None = None,
    source_module: str | None = None,
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
) -> Page[ReminderRead]:
    ids = _scope_ids(session, user, person_id)
    if wake_snoozed(session, ids):
        session.commit()
    query = select(Reminder)
    if ids is not None:
        query = query.where(Reminder.person_id.in_(ids))
    if status:
        query = query.where(Reminder.status == status)
    now = utcnow()
    order = Reminder.due_at
    if view in ("open", "due_soon", "overdue"):
        query = query.where(Reminder.status == "open")
        if view == "overdue":
            query = query.where(Reminder.due_at < now)
        elif view == "due_soon":
            query = query.where(Reminder.due_at >= now, Reminder.due_at < now + timedelta(days=due_soon_days(session)))
    elif view == "active":
        query = query.where(Reminder.status.in_(("open", "snoozed")))
    elif view in ("snoozed", "done", "dismissed"):
        query = query.where(Reminder.status == view)
        if view == "done":
            order = Reminder.done_at.desc()
        elif view == "dismissed":
            order = Reminder.updated_at.desc()
    if due_before:
        query = query.where(Reminder.due_at < due_before)
    if source_module:
        query = query.where(Reminder.source_module == source_module)
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = session.scalars(query.order_by(order, Reminder.id).limit(limit).offset(offset))
    return Page(items=[ReminderRead.model_validate(r) for r in rows], total=total)


@router.get("/counts", response_model=ReminderCounts)
def counts(user: CurrentUser, session: SessionDep, person_id: str | None = None) -> ReminderCounts:
    ids = _scope_ids(session, user, person_id)
    if wake_snoozed(session, ids):
        session.commit()
    return ReminderCounts(**reminder_counts(session, ids), due_soon_days=due_soon_days(session))


@router.post("", response_model=ReminderRead, status_code=status.HTTP_201_CREATED)
def create_reminder(
    body: ReminderCreate, user: CurrentUser, session: SessionDep, registry: RegistryDep
) -> ReminderRead:
    """Manual reminder (``origin=manual``); optional repeat rule (RFC 5545 RRULE, e.g. ``FREQ=YEARLY``)."""
    require_person_access(session, user, body.person_id, write=True)
    target_type = target_id = None
    if body.target is not None:
        owner = resolve_target(session, registry, user, body.target.type, body.target.id, write=False)
        if owner is not None and owner != body.person_id:
            raise bad_request("cross_person_target", "The target belongs to another person")
        target_type, target_id = body.target.type, body.target.id
    try:
        rrule = validate_rrule(body.rrule) if body.rrule else None
    except ValueError as exc:
        raise bad_request("invalid_rrule", "Invalid repeat rule") from exc
    reminder = Reminder(
        person_id=body.person_id,
        source_module="manual",
        key=new_id(),
        origin="manual",
        target_type=target_type,
        target_id=target_id,
        title=body.title.strip(),
        details=body.details,
        due_at=body.due_at,
        rrule=rrule,
    )
    session.add(reminder)
    session.commit()
    return ReminderRead.model_validate(reminder)


# --- calendar feed (token auth) - before /{reminder_id} routes ------------------------------------
@router.get(
    "/calendar.ics",
    response_class=Response,
    responses={200: {"content": {"text/calendar": {}}, "description": "iCalendar feed"}},
)
def calendar_feed(token: Annotated[ApiToken, Depends(ical.calendar_token)], session: SessionDep) -> Response:
    """iCal feed of open reminders. Auth: API token with scope ``calendar`` (Bearer, Basic password or ``?token=``)."""
    person_ids = ical.token_person_ids(session, token)
    body = ical.build_calendar(session, person_ids)
    return Response(
        content=body,
        media_type="text/calendar; charset=utf-8",
        headers={"Cache-Control": "private, no-store", "Content-Disposition": 'inline; filename="gesundheitsakte.ics"'},
    )


@router.get("/calendar-tokens", response_model=list[CalendarTokenRead])
def list_calendar_tokens(user: CurrentUser, session: SessionDep) -> list[CalendarTokenRead]:
    query = select(ApiToken).order_by(ApiToken.created_at.desc())
    if not user.is_admin:
        query = query.where(ApiToken.created_by == user.id)
    return [CalendarTokenRead.model_validate(t) for t in session.scalars(query) if ical.SCOPE in (t.scopes or [])]


@router.post("/calendar-tokens", response_model=CalendarTokenCreated, status_code=status.HTTP_201_CREATED)
def create_calendar_token(body: CalendarTokenCreate, user: CurrentUser, session: SessionDep) -> CalendarTokenCreated:
    """Token with scope ``calendar`` only. Members must bind it to a person they can read. Revoke under
    Einstellungen › API-Tokens (``DELETE /api/v1/auth/tokens/{id}``)."""
    if body.person_id is None and not user.is_admin:
        raise bad_request("person_required", "Members can only create tokens bound to a person")
    if body.person_id is not None:
        require_person_access(session, user, body.person_id)
    token, raw = create_api_token(session, body.name.strip(), [ical.SCOPE], body.person_id, user.id)
    session.commit()
    return CalendarTokenCreated(
        **CalendarTokenRead.model_validate(token).model_dump(by_alias=False),
        token=raw,
        feed_path="/api/v1/reminders/calendar.ics",
    )


# --- sync ------------------------------------------------------------------------------------------
@router.post("/sync", response_model=SyncResult)
def sync(person: WritablePerson, session: SessionDep, registry: RegistryDep) -> SyncResult:
    """Regenerate reminders from all ReminderProviders for ``person_id``."""
    created = sync_reminders(session, registry, person.id)
    session.commit()
    return SyncResult(created=created)


@router.post("/sync-all", response_model=SyncAllResult)
def sync_everyone(user: CurrentUser, session: SessionDep, registry: RegistryDep) -> SyncAllResult:
    """Sync all persons the user may write (admins: everyone). Also runs daily and after startup."""
    ids = accessible_person_ids(session, user, write=True)
    result = sync_all(session, registry, None if ids is None else sorted(ids))
    session.commit()
    return SyncAllResult(**result)


# --- notifications (admin) -------------------------------------------------------------------------
@router.get("/notify-settings", response_model=NotifySettings)
def get_notify_settings(_admin: AdminUser, session: SessionDep) -> NotifySettings:
    return _notify_settings(session)


@router.put("/notify-settings", response_model=NotifySettings)
def update_notify_settings(body: NotifySettingsUpdate, _admin: AdminUser, session: SessionDep) -> NotifySettings:
    for field, key in (
        ("digest_enabled", "reminders.digest_enabled"),
        ("digest_hour", "reminders.digest_hour"),
        ("digest_details", "reminders.digest_details"),
        ("due_soon_days", "reminders.due_soon_days"),
        ("ical_person_names", "reminders.ical_person_names"),
        ("ical_details", "reminders.ical_details"),
    ):
        value = getattr(body, field)
        if value is not None:
            set_setting(session, key, value)
    session.flush()
    notify.schedule_digest(session)
    session.commit()
    return _notify_settings(session)


@router.get("/channels", response_model=list[ChannelRead])
def list_channels(_admin: AdminUser, session: SessionDep) -> list[ChannelRead]:
    rows = session.scalars(select(ReminderChannel).order_by(ReminderChannel.created_at))
    return [_channel_read(c) for c in rows]


@router.post("/channels", response_model=ChannelRead, status_code=status.HTTP_201_CREATED)
def create_channel(body: ChannelCreate, _admin: AdminUser, session: SessionDep) -> ChannelRead:
    url = body.url.strip()
    if not notify.valid_apprise_url(url):
        raise bad_request("invalid_apprise_url", "Apprise does not understand this URL")
    channel = ReminderChannel(label=body.label.strip(), url=url, enabled=body.enabled)
    session.add(channel)
    session.commit()
    return _channel_read(channel)


@router.patch("/channels/{channel_id}", response_model=ChannelRead)
def update_channel(channel_id: str, body: ChannelUpdate, _admin: AdminUser, session: SessionDep) -> ChannelRead:
    channel = session.get(ReminderChannel, channel_id)
    if channel is None:
        raise not_found("channel")
    if body.url is not None:
        url = body.url.strip()
        if not notify.valid_apprise_url(url):
            raise bad_request("invalid_apprise_url", "Apprise does not understand this URL")
        channel.url = url
    if body.label is not None:
        channel.label = body.label.strip()
    if body.enabled is not None:
        channel.enabled = body.enabled
    session.commit()
    return _channel_read(channel)


@router.delete("/channels/{channel_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_channel(channel_id: str, _admin: AdminUser, session: SessionDep) -> None:
    channel = session.get(ReminderChannel, channel_id)
    if channel is None:
        raise not_found("channel")
    session.delete(channel)
    session.commit()


@router.post("/channels/{channel_id}/test", response_model=SendResult)
def test_channel(channel_id: str, _admin: AdminUser, session: SessionDep) -> SendResult:
    """Send a fixed test message (no health data) to one channel."""
    channel = session.get(ReminderChannel, channel_id)
    if channel is None:
        raise not_found("channel")
    lang = get_setting(session, "language", default="de")
    try:
        notify.send_apprise([channel.url], notify.t("test.title", lang), notify.t("test.body", lang))
    except Exception as exc:
        channel.last_error = (str(exc) if isinstance(exc, notify.NotifyError) else type(exc).__name__)[:300]
        session.commit()
        return SendResult(sent=False, reason="send_failed", error=channel.last_error)
    channel.last_sent_at, channel.last_error = utcnow(), None
    session.commit()
    return SendResult(sent=True)


@router.get("/digest/preview", response_model=DigestPreview)
def digest_preview(_admin: AdminUser, session: SessionDep) -> DigestPreview:
    """Exactly what the next digest would send right now."""
    lang = get_setting(session, "language", default="de")
    title, body, count = notify.build_digest(session, details=notify.digest_settings(session).details, lang=lang)
    session.commit()
    return DigestPreview(title=title, body=body, count=count)


@router.post("/digest/send", response_model=SendResult)
def digest_send(_admin: AdminUser, session: SessionDep) -> SendResult:
    """Send the digest now to all enabled channels (also when nothing is due: then a short note)."""
    result = notify.send_digest(session, force=True, commit=session.commit)
    session.commit()
    return SendResult(sent=result["sent"], count=result["count"], reason=result["reason"])


# --- single reminder -------------------------------------------------------------------------------
@router.get("/{reminder_id}", response_model=ReminderRead)
def get_reminder(reminder_id: str, user: CurrentUser, session: SessionDep) -> ReminderRead:
    return ReminderRead.model_validate(_get(session, user, reminder_id, write=False))


@router.patch("/{reminder_id}", response_model=ReminderRead)
def update_reminder(reminder_id: str, body: ReminderUpdate, user: CurrentUser, session: SessionDep) -> ReminderRead:
    """Edit a manual reminder (generated ones follow their module and can only be snoozed/done/dismissed)."""
    reminder = _get(session, user, reminder_id, write=True)
    if reminder.origin == "generated":
        raise bad_request("generated_reminder", "Generated reminders are updated by their module")
    changes = body.model_dump(exclude_unset=True, by_alias=False)
    if changes.get("title"):
        reminder.title = changes["title"].strip()
    if changes.get("due_at"):
        reminder.due_at = changes["due_at"]
    if "details" in changes:
        reminder.details = changes["details"]
    if "rrule" in changes:
        try:
            reminder.rrule = validate_rrule(changes["rrule"]) if changes["rrule"] else None
        except ValueError as exc:
            raise bad_request("invalid_rrule", "Invalid repeat rule") from exc
    session.commit()
    return ReminderRead.model_validate(reminder)


@router.delete("/{reminder_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_reminder(reminder_id: str, user: CurrentUser, session: SessionDep) -> None:
    reminder = _get(session, user, reminder_id, write=True)
    if reminder.origin == "generated":
        raise bad_request("generated_reminder", "Generated reminders can be dismissed, not deleted")
    session.delete(reminder)
    session.commit()


@router.post("/{reminder_id}/status", response_model=ReminderStatusResult)
def set_status(
    reminder_id: str, body: ReminderStatusUpdate, user: CurrentUser, session: SessionDep
) -> ReminderStatusResult:
    reminder = _get(session, user, reminder_id, write=True)
    if body.status == "snoozed":
        if body.snoozed_until is None:
            raise bad_request("snoozed_until_required", "snoozed_until is required when snoozing")
        if body.snoozed_until <= utcnow():
            raise bad_request("snoozed_until_past", "snoozed_until must be in the future")
    following = None
    if body.status == "done":
        following = complete(session, reminder)
    else:
        reminder.status = body.status
        reminder.snoozed_until = body.snoozed_until if body.status == "snoozed" else None
        reminder.done_at = None
    session.commit()
    result = ReminderStatusResult(**ReminderRead.model_validate(reminder).model_dump(by_alias=False))
    result.next = ReminderRead.model_validate(following) if following is not None else None
    return result
