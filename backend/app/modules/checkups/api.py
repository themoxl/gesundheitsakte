"""Router, mounted at ``/api/v1/checkups``.

* ``/entries`` CRUD (person scoped)
* ``GET /rules`` catalog rules with source, validity and ``needsReview``
* ``GET /status?person_id=`` state per rule ("laut Katalog fällig ab …"), record only
* ``GET /bonus?person_id=`` Zahn-Bonusheft years, streak and level (§55 SGB V)
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.catalog import CatalogError
from app.core.auth import CurrentUser, ReadablePerson, User, require_person_access
from app.core.documents.models import Document
from app.core.providers.models import Provider
from app.db import SessionDep
from app.errors import ApiError, bad_request, not_found
from app.modules.checkups.catalog import AgeWindow, Catalog, CatalogRule, I18nText
from app.modules.checkups.engine import RuleStatus, normalize_done_on
from app.modules.checkups.models import CheckupEntry
from app.modules.checkups.schemas import (
    AgeRangeRead,
    AgeWindowRead,
    BonusLevelRead,
    BonusRead,
    BonusYearRead,
    CheckupEntryCreate,
    CheckupEntryRead,
    CheckupEntryUpdate,
    CheckupRuleRead,
    CheckupRuleStatusRead,
    CheckupStatusRead,
    EntrySummaryRead,
    IntervalRead,
    LocalizedText,
    OffsetRead,
    SourceLinkRead,
)
from app.modules.checkups.service import (
    person_bonus,
    person_entries,
    person_statuses,
    session_catalog,
    today_local,
)
from app.schemas import Page

router = APIRouter()


def _catalog(session: Session) -> Catalog:
    try:
        return session_catalog(session)
    except CatalogError as exc:
        raise ApiError(500, "checkups_catalog_invalid", "The checkup catalog is invalid") from exc


def _text(value: I18nText | None) -> LocalizedText | None:
    return LocalizedText(de=value.de, en=value.en) if value else None


def _window(value: AgeWindow | None) -> AgeWindowRead | None:
    if value is None:
        return None
    return AgeWindowRead(
        start=OffsetRead.model_validate(value.start.model_dump()),
        end=OffsetRead.model_validate(value.end.model_dump()),
        label=_text(value.label),
    )


def rule_read(item: CatalogRule) -> CheckupRuleRead:
    rule = item.rule
    interval = rule.interval.model_dump()
    return CheckupRuleRead(
        id=rule.id,
        names=LocalizedText(de=rule.names.de, en=rule.names.en),
        group=rule.group,
        sex=rule.sex,
        age=AgeRangeRead(min=rule.age.min, max=rule.age.max) if rule.age else None,
        window=_window(rule.window),
        tolerance=_window(rule.tolerance),
        interval=IntervalRead.model_validate(interval),
        source_url=rule.source_url,
        source=item.source,
        authority=item.authority,
        notes=_text(rule.notes),
        needs_review=rule.needs_review,
        valid_from=item.valid_from,
        valid_until=item.valid_until,
        review_by=rule.review_by,
        start_unknown=rule.start_unknown,
        file=item.file,
    )


def status_read(item: CatalogRule, result: RuleStatus) -> CheckupRuleStatusRead:
    rule = item.rule
    last = result.last
    return CheckupRuleStatusRead(
        rule_id=rule.id,
        names=LocalizedText(de=rule.names.de, en=rule.names.en),
        group=rule.group,
        interval_type=rule.interval.type,
        state=result.state,
        applicable=result.applicable,
        reason_code=result.reason,
        reason_params=result.params,
        next_due=result.next_due,
        next_due_precision=result.next_due_precision,
        due_until=result.due_until,
        window_start=result.window_start,
        window_end=result.window_end,
        last_entry=EntrySummaryRead(id=last.id, done_on=last.done_on, precision=last.precision) if last else None,
        entry_count=result.entry_count,
        source_url=rule.source_url,
        authority=item.authority,
        needs_review=rule.needs_review,
        notes=_text(rule.notes),
        review_by=rule.review_by,
    )


def _get(session: Session, user: User, entry_id: str, *, write: bool = False) -> CheckupEntry:
    entry = session.get(CheckupEntry, entry_id)
    if entry is None:
        raise not_found("entry")
    require_person_access(session, user, entry.person_id, write=write)
    return entry


def _validate(session: Session, final: dict[str, Any], person_id: str, changed: Collection[str]) -> None:
    """Checks for create and update. ``final`` = resulting field values, ``changed`` = fields sent."""
    rule_id = final.get("rule_id")
    if "rule_id" in changed and rule_id is not None and _catalog(session).get(rule_id) is None:
        raise bad_request("unknown_rule", "Unknown checkup rule")
    if rule_id is None and not final.get("title"):
        raise bad_request("title_required", "A title is required when no rule is chosen")
    done_on = final.get("done_on")
    if "done_on" in changed and done_on is not None and done_on > today_local() + timedelta(days=1):
        raise bad_request("date_in_future", "The date of a checkup that was done cannot be in the future")
    provider_id = final.get("provider_id")
    if "provider_id" in changed and provider_id is not None and session.get(Provider, provider_id) is None:
        raise bad_request("unknown_provider", "Unknown provider")
    document_id = final.get("document_id")
    if "document_id" in changed and document_id is not None:
        document = session.get(Document, document_id)
        if document is None or document.person_id != person_id:
            raise bad_request("unknown_document", "Unknown document")


@router.get("/entries", response_model=Page[CheckupEntryRead])
def list_entries(
    person: ReadablePerson,
    session: SessionDep,
    rule_id: str | None = None,
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
) -> Page[CheckupEntryRead]:
    query = select(CheckupEntry).where(CheckupEntry.person_id == person.id)
    if rule_id:
        query = query.where(CheckupEntry.rule_id == rule_id)
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = session.scalars(
        query.order_by(CheckupEntry.done_on.desc(), CheckupEntry.created_at.desc()).limit(limit).offset(offset)
    )
    return Page(items=[CheckupEntryRead.model_validate(r) for r in rows], total=total)


@router.post("/entries", response_model=CheckupEntryRead, status_code=status.HTTP_201_CREATED)
def create_entry(body: CheckupEntryCreate, user: CurrentUser, session: SessionDep) -> CheckupEntryRead:
    require_person_access(session, user, body.person_id, write=True)
    values = body.model_dump(by_alias=False)
    _validate(session, values, body.person_id, values.keys())
    values["done_on"] = normalize_done_on(body.done_on, body.precision)
    entry = CheckupEntry(**values)
    session.add(entry)
    session.commit()
    return CheckupEntryRead.model_validate(entry)


@router.get("/entries/{entry_id}", response_model=CheckupEntryRead)
def get_entry(entry_id: str, user: CurrentUser, session: SessionDep) -> CheckupEntryRead:
    return CheckupEntryRead.model_validate(_get(session, user, entry_id))


@router.patch("/entries/{entry_id}", response_model=CheckupEntryRead)
def update_entry(entry_id: str, body: CheckupEntryUpdate, user: CurrentUser, session: SessionDep) -> CheckupEntryRead:
    entry = _get(session, user, entry_id, write=True)
    changes = body.model_dump(exclude_unset=True, by_alias=False)
    if changes.get("done_on", ...) is None or changes.get("precision", ...) is None:
        raise bad_request("field_required", "done_on and precision cannot be cleared")
    current = {
        key: getattr(entry, key)
        for key in ("rule_id", "title", "done_on", "precision", "provider_id", "provider_name", "document_id", "notes")
    }
    final = {**current, **changes}
    _validate(session, final, entry.person_id, changes.keys())
    final["done_on"] = normalize_done_on(final["done_on"], final["precision"])
    for key in changes.keys() | {"done_on"}:
        setattr(entry, key, final[key])
    session.commit()
    return CheckupEntryRead.model_validate(entry)


@router.delete("/entries/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_entry(entry_id: str, user: CurrentUser, session: SessionDep) -> None:
    session.delete(_get(session, user, entry_id, write=True))
    session.commit()


@router.get("/rules", response_model=Page[CheckupRuleRead])
def list_rules(_user: CurrentUser, session: SessionDep) -> Page[CheckupRuleRead]:
    catalog = _catalog(session)
    items = [rule_read(item) for item in catalog.rules.values()]
    return Page(items=items, total=len(items))


@router.get("/status", response_model=CheckupStatusRead)
def get_status(person: ReadablePerson, session: SessionDep) -> CheckupStatusRead:
    catalog = _catalog(session)
    today = today_local()
    results = person_statuses(session, person, catalog, today)
    return CheckupStatusRead(
        person_id=person.id,
        today=today,
        birth_date_missing=person.birth_date is None,
        sex_missing=person.sex_for_reference not in ("female", "male"),
        items=[status_read(item, result) for item, result in results],
    )


@router.get("/bonus", response_model=BonusRead)
def get_bonus(person: ReadablePerson, session: SessionDep) -> BonusRead:
    catalog = _catalog(session)
    today = today_local()
    config = catalog.bonus
    entries = person_entries(session, person.id)
    result = person_bonus(session, person, catalog, today, entries)
    if config is None or result is None:
        return BonusRead(
            person_id=person.id,
            today=today,
            available=False,
            rule_ids=[],
            years=[],
            streak_years=0,
            streak_start=None,
            streak_end=None,
            tolerated_gap_year=None,
            exempt_years=[],
            tolerated_gaps=0,
            percent=None,
            levels=[],
            next_level=None,
            years_to_next_level=None,
            birth_date_missing=person.birth_date is None,
            needs_review=False,
            sources=[],
            notes=None,
            unverified_notes=[],
        )
    return BonusRead(
        person_id=person.id,
        today=today,
        available=True,
        rule_ids=list(config.rules),
        years=[
            BonusYearRead(
                year=y.year,
                mode=y.mode,
                entry_count=y.entry_count,
                first_half=y.first_half,
                second_half=y.second_half,
                status=y.status,
                in_streak=y.in_streak,
            )
            for y in result.years
        ],
        streak_years=result.streak_years,
        streak_start=result.streak_start,
        streak_end=result.streak_end,
        tolerated_gap_year=result.tolerated_gap_year,
        exempt_years=list(config.exempt_years),
        tolerated_gaps=config.tolerated_gaps,
        percent=result.percent,
        levels=[BonusLevelRead(years=level.years, percent=level.percent) for level in config.levels],
        next_level=(
            BonusLevelRead(years=result.next_level.years, percent=result.next_level.percent)
            if result.next_level
            else None
        ),
        years_to_next_level=result.years_to_next_level,
        birth_date_missing=result.birth_date_missing,
        needs_review=config.needs_review,
        sources=[SourceLinkRead(label=s.label, url=s.url) for s in config.sources],
        notes=_text(config.notes),
        unverified_notes=[LocalizedText(de=n.de, en=n.en) for n in config.unverified_notes],
    )
