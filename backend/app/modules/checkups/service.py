"""Glue between database, catalog and the pure engines (no commits, read-only)."""

from __future__ import annotations

import logging
from datetime import date, datetime
from typing import cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.catalog import CatalogError
from app.core.persons.models import Person
from app.db import session_settings
from app.i18n import DISPLAY_TZ, format_date, translator
from app.modules.checkups.bonus import BonusResult, compute_bonus
from app.modules.checkups.catalog import Catalog, CatalogRule, get_catalog, known_rule_name
from app.modules.checkups.engine import EntryFact, PersonFacts, Precision, RuleStatus, evaluate_all
from app.modules.checkups.models import CheckupEntry

log = logging.getLogger(__name__)
t = translator("app.modules.checkups")


def today_local(now: datetime | None = None) -> date:
    """Today in the display time zone (Europe/Berlin)."""
    current = now or datetime.now(DISPLAY_TZ)
    return current.astimezone(DISPLAY_TZ).date() if current.tzinfo else current.date()


def session_catalog(session: Session) -> Catalog:
    """Catalog of the app that owns ``session``; raises :class:`CatalogError` when invalid."""
    return get_catalog(session_settings(session).catalog_dir)


def safe_catalog(session: Session) -> Catalog | None:
    """Like :func:`session_catalog`, but logs and returns ``None`` (for read-only providers)."""
    try:
        return session_catalog(session)
    except CatalogError as exc:
        log.warning("Checkup catalog invalid: %s", exc)
        return None


def person_facts(person: Person) -> PersonFacts:
    return PersonFacts(birth_date=person.birth_date, sex=person.sex_for_reference)


def entry_fact(entry: CheckupEntry) -> EntryFact:
    return EntryFact(id=entry.id, done_on=entry.done_on, precision=cast(Precision, entry.precision))


def person_entries(session: Session, person_id: str) -> list[CheckupEntry]:
    query = select(CheckupEntry).where(CheckupEntry.person_id == person_id)
    return list(session.scalars(query.order_by(CheckupEntry.done_on.desc(), CheckupEntry.created_at.desc())))


def entries_by_rule(entries: list[CheckupEntry]) -> dict[str, list[EntryFact]]:
    grouped: dict[str, list[EntryFact]] = {}
    for entry in entries:
        if entry.rule_id:
            grouped.setdefault(entry.rule_id, []).append(entry_fact(entry))
    return grouped


def person_statuses(
    session: Session, person: Person, catalog: Catalog, today: date, entries: list[CheckupEntry] | None = None
) -> list[tuple[CatalogRule, RuleStatus]]:
    rows = person_entries(session, person.id) if entries is None else entries
    return evaluate_all(list(catalog.rules.values()), person_facts(person), entries_by_rule(rows), today)


def person_bonus(
    session: Session, person: Person, catalog: Catalog, today: date, entries: list[CheckupEntry] | None = None
) -> BonusResult | None:
    if catalog.bonus is None:
        return None
    rows = person_entries(session, person.id) if entries is None else entries
    counted = set(catalog.bonus.rules)
    facts = [entry_fact(e) for e in rows if e.rule_id in counted]
    return compute_bonus(facts, person.birth_date, today, catalog.bonus)


def entry_label(entry: CheckupEntry, catalog: Catalog | None = None, lang: str = "de") -> str:
    """Human label: the free title, else the rule name (catalog, else any loaded catalog, else the id)."""
    if entry.title:
        return entry.title
    rule = catalog.get(entry.rule_id) if catalog else None
    if rule is not None:
        return rule.name(lang)
    return known_rule_name(entry.rule_id, lang) or (entry.rule_id or "Vorsorge")


# --- texts for Thea, summary and reminders -----------------------------------------------------------


def format_precise(value: date, precision: str, lang: str = "de") -> str:
    """``12.05.2023`` / ``05/2023`` / ``2023`` (English day format ISO, like ``format_date``)."""
    if precision == "year":
        return str(value.year)
    if precision == "month":
        return f"{value.month:02d}/{value.year}"
    return format_date(value, lang)


def status_text(status: RuleStatus, lang: str = "de") -> str:
    """Short neutral state text, e.g. "fällig seit 01/2025" (no evaluation, no advice)."""
    due = format_precise(status.next_due, status.next_due_precision, lang) if status.next_due else None
    until = format_date(status.due_until, lang) if status.due_until else None
    if status.state == "due":
        if status.reason in ("window_open", "tolerance_open") and until:
            return t("state_text.due_until", lang, date=until)
        return t("state_text.due_since", lang, date=due) if due else t("state_text.due", lang)
    if status.state == "due_soon":
        return t("state_text.due_from", lang, date=due) if due else t("state_text.due_soon", lang)
    if status.state == "ok":
        return t("state_text.ok_next", lang, date=due) if due else t("state_text.ok", lang)
    if status.state == "not_yet":
        return t("state_text.not_yet", lang, date=due) if due else t("state_text.not_yet_plain", lang)
    if status.state == "done_once":
        return t("state_text.done_once", lang)
    return t(f"reason.{status.reason}", lang)
