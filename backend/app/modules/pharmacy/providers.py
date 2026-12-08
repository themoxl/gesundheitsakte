"""Contract implementations of the pharmacy module (read-only, fast)."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, date, datetime, time

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.export.contract import ModelExportProvider
from app.core.reminders.contract import ReminderSpec
from app.core.search.contract import SearchHit
from app.core.thea.contract import (
    ResolvedTheaContext,
    TheaEntityRef,
    TheaFact,
    TheaSource,
    TheaStatement,
    statement_id,
)
from app.core.timeline.contract import TimelineEvent
from app.entities import EntityType
from app.i18n import DISPLAY_TZ, format_date, translator
from app.modules.medcommon.expiry import SOON_MONTHS
from app.modules.medcommon.models import MedicationSupply
from app.modules.medcommon.supply import compute_reach, lead_days_setting
from app.modules.pharmacy.models import PharmacyItem, PharmacyReceipt
from app.modules.pharmacy.service import household_person_id, item_expiry
from app.schemas import EntityRef

MODULE = "pharmacy"
ENTITY = "pharmacy_item"
MAX_TEXT = 200
REACH_REMINDER_DAYS = 14  # create "Rezept holen" reminders two weeks ahead (calendar convenience)
t = translator(__package__)


def item_url(item_id: str) -> str:
    return f"/pharmacy?item={item_id}"


def _label(item: PharmacyItem) -> str:
    return " ".join(x for x in (item.name, item.strength) if x)


pharmacy_entity = EntityType(name=ENTITY, model=PharmacyItem, label=_label, url="/pharmacy?item={id}")


def _at(day: date) -> datetime:
    return datetime.combine(day, time(12, 0), tzinfo=UTC)


def plural(key: str, count: int) -> str:
    return f"{key}_one" if count == 1 else key


def _clip(text: str) -> str:
    return text if len(text) <= MAX_TEXT else text[: MAX_TEXT - 1] + "…"


def _today(ctx: ResolvedTheaContext | None = None) -> date:
    now = ctx.now if ctx is not None and ctx.now is not None else datetime.now(UTC)
    return now.astimezone(DISPLAY_TZ).date()


def _ref(item: PharmacyItem) -> TheaEntityRef:
    return TheaEntityRef(type=ENTITY, id=item.id, label=_label(item))


def _in_stock(session: Session, person_id: str | None, *, include_household: bool) -> list[PharmacyItem]:
    query = select(PharmacyItem).where(PharmacyItem.status == "in_stock")
    if person_id is None:
        query = query.where(PharmacyItem.person_id.is_(None))
    elif include_household:
        query = query.where(or_(PharmacyItem.person_id == person_id, PharmacyItem.person_id.is_(None)))
    else:
        query = query.where(PharmacyItem.person_id == person_id)
    return list(session.scalars(query.order_by(PharmacyItem.expiry, PharmacyItem.name)))


def _sources(items: list[PharmacyItem], start: int = 1, limit: int = 3) -> list[TheaSource]:
    return [
        TheaSource(id=f"Q{start + index}", kind="entry", ref=_ref(item)) for index, item in enumerate(items[:limit])
    ]


def _qrange(sources: list[TheaSource]) -> str:
    if not sources:
        return ""
    return f"[{sources[0].id}]" if len(sources) == 1 else f"[{sources[0].id}–{sources[-1].id}]"


class PharmacyTimeline:
    """Facts with a date: package opened, package expired (only in the past)."""

    module = MODULE

    def events(self, session: Session, person_id: str, start: datetime | None, end: datetime | None, lang: str = "de"):
        today = _today()
        events: list[TimelineEvent] = []
        for item in session.scalars(select(PharmacyItem).where(PharmacyItem.person_id == person_id)):
            dated: list[tuple[str, date, str]] = []
            if item.opened_at:
                dated.append(("opened", item.opened_at, t("timeline.opened", lang, name=_label(item))))
            effective, _, state = item_expiry(item, today)
            if effective and state == "expired":
                dated.append(("expired", effective, t("timeline.expired", lang, name=_label(item))))
            for kind, day, title in dated:
                at = _at(day)
                if (start and at < start) or (end and at >= end):
                    continue
                events.append(
                    TimelineEvent(
                        id=f"{MODULE}:{ENTITY}:{item.id}:{kind}",
                        person_id=person_id,
                        module=MODULE,
                        kind=f"package_{kind}",
                        at=at,
                        precision="date",
                        title=title,
                        icon="box",
                        color="chart-5",
                        ref=EntityRef(type=ENTITY, id=item.id, label=_label(item)),
                        url=item_url(item.id),
                    )
                )
        return events


class PharmacyThea:
    """Counts and dates with sources ("2 Packungen sind abgelaufen [Q1–Q2]."). Never "noch verwendbar"."""

    module = MODULE

    def statements(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        lang = ctx.lang
        today = _today(ctx)
        person_id = ctx.person.id if ctx.person is not None else None
        items = _in_stock(session, person_id, include_household=True)
        selected = ctx.selection.id if ctx.selection and ctx.selection.type == ENTITY else None
        out: list[TheaStatement] = []
        if selected:
            item = next((i for i in items if i.id == selected), None) or session.get(PharmacyItem, selected)
            if item is not None and (item.person_id is None or item.person_id == person_id):
                out.extend(self._item_statements(ctx, item, today))
        next_q = 1 + sum(len(s.sources) for s in out)
        expired, soon, this_month = [], [], []
        for item in items:
            effective, _, state = item_expiry(item, today)
            if state == "expired":
                expired.append(item)
            elif state == "soon" and effective is not None:
                soon.append(item)
                if (effective.year, effective.month) == (today.year, today.month):
                    this_month.append(item)
        if expired:
            sources = _sources(expired, start=next_q)
            next_q += len(sources)
            out.append(
                TheaStatement(
                    id=statement_id("fakt", MODULE, ["expired", *[i.id for i in expired]], ctx.data_version),
                    kind="fakt",
                    tone="beachten",
                    text=_clip(t(plural("thea.expired", len(expired)), lang, count=len(expired), q=_qrange(sources))),
                    sources=sources,
                    target=sources[0].ref,
                )
            )
        if this_month:
            sources = _sources(this_month, start=next_q)
            next_q += len(sources)
            out.append(
                TheaStatement(
                    id=statement_id("fakt", MODULE, ["month", *[i.id for i in this_month]], ctx.data_version),
                    kind="fakt",
                    text=_clip(
                        t(plural("thea.this_month", len(this_month)), lang, count=len(this_month), q=_qrange(sources))
                    ),
                    sources=sources,
                    target=sources[0].ref,
                )
            )
        if soon:
            sources = _sources(soon, start=next_q)
            next_q += len(sources)
            out.append(
                TheaStatement(
                    id=statement_id("fakt", MODULE, ["soon", *[i.id for i in soon]], ctx.data_version),
                    kind="fakt",
                    text=_clip(
                        t(plural("thea.soon", len(soon)), lang, count=len(soon), months=SOON_MONTHS, q=_qrange(sources))
                    ),
                    sources=sources,
                    target=sources[0].ref,
                )
            )
        opened = Counter(i.name for i in items if i.opened_at)
        for name, count in opened.items():
            if count >= 2:
                out.append(
                    TheaStatement(
                        id=statement_id("hinweis", MODULE, ["opened", name, str(count)], ctx.data_version),
                        kind="hinweis",
                        text=_clip(t("thea.opened", lang, name=name, count=count)),
                    )
                )
        if person_id is not None:
            out.extend(self._reach(ctx, session, person_id, today, next_q))
        return out[:8]

    def _item_statements(self, ctx: ResolvedTheaContext, item: PharmacyItem, today: date) -> list[TheaStatement]:
        lang = ctx.lang
        effective, source_kind, state = item_expiry(item, today)
        if effective is None:
            return []
        source = TheaSource(id="Q1", kind="entry", ref=_ref(item))
        if source_kind == "opened":
            key = "thea.item_opened_expired" if state == "expired" else "thea.item_opened"
        else:
            key = "thea.item_expired" if state == "expired" else "thea.item_expiry"
        if item.expiry_precision == "month" and source_kind == "printed":
            when = f"{effective.month:02d}/{effective.year}"
        else:
            when = format_date(effective, lang)
        return [
            TheaStatement(
                id=statement_id("fakt", MODULE, [item.id, str(effective)], ctx.data_version),
                kind="fakt",
                text=_clip(t(key, lang, name=_label(item), date=when)),
                sources=[source],
                target=source.ref,
            )
        ]

    def _reach(
        self, ctx: ResolvedTheaContext, session: Session, person_id: str, today: date, next_q: int
    ) -> list[TheaStatement]:
        lang = ctx.lang
        lead = lead_days_setting(session)
        out: list[TheaStatement] = []
        supplies = session.scalars(
            select(MedicationSupply).where(MedicationSupply.person_id == person_id, MedicationSupply.status == "active")
        )
        for supply in supplies:
            reach = compute_reach(supply, lead)
            if reach.status != "ok" or reach.reach_until is None or reach.reorder_by is None:
                continue
            if (reach.reorder_by - today).days > REACH_REMINDER_DAYS:
                continue
            qid = f"Q{next_q}"
            next_q += 1
            source = TheaSource(
                id=qid,
                kind="derived",
                ref=TheaEntityRef(type="medication", id=supply.medication_id, label=supply.name),
                locator=t("thea.reach_locator", lang),
            )
            out.append(
                TheaStatement(
                    id=statement_id(
                        "erinnerung", MODULE, [supply.medication_id, str(reach.reach_until)], ctx.data_version
                    ),
                    kind="erinnerung",
                    text=_clip(
                        t(
                            "thea.reach",
                            lang,
                            name=supply.name,
                            until=format_date(reach.reach_until, lang),
                            reorder=format_date(reach.reorder_by, lang),
                            q=qid,
                        )
                    ),
                    sources=[source],
                    target=source.ref,
                )
            )
        return out

    def facts(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaFact]:
        today = _today(ctx)
        person_id = ctx.person.id if ctx.person is not None else None
        facts: list[TheaFact] = []
        for index, item in enumerate(_in_stock(session, person_id, include_household=True)[:40], start=1):
            effective, _, state = item_expiry(item, today)
            qid = f"Q{index}"
            facts.append(
                TheaFact(
                    id=qid,
                    label=_label(item),
                    value=t(f"states.{state}", ctx.lang),
                    at=_at(effective) if effective else None,
                    source=TheaSource(id=qid, kind="entry", ref=_ref(item)),
                )
            )
        return facts


class PharmacyReminders:
    """Expiry (≤ 3 months / expired) and "Rezept holen bis" from the Reichweite. Household packages go to the
    person chosen in the pharmacy settings (none chosen = no household reminders)."""

    module = MODULE

    def generate(self, session: Session, person_id: str) -> list[ReminderSpec]:
        today = _today()
        include_household = household_person_id(session) == person_id
        specs: list[ReminderSpec] = []
        for item in _in_stock(session, person_id, include_household=include_household):
            effective, _, state = item_expiry(item, today)
            if effective is None or state not in ("soon", "expired"):
                continue
            key = "reminders.expired" if state == "expired" else "reminders.expiry"
            specs.append(
                ReminderSpec(
                    key=f"{MODULE}:expiry:{item.id}",
                    title=t(key, "de", name=_label(item), date=format_date(effective, "de")),
                    details=item.location,
                    due_at=_at(effective),
                    target=EntityRef(type=ENTITY, id=item.id, label=_label(item)),
                )
            )
        lead = lead_days_setting(session)
        supplies = session.scalars(
            select(MedicationSupply).where(MedicationSupply.person_id == person_id, MedicationSupply.status == "active")
        )
        for supply in supplies:
            reach = compute_reach(supply, lead)
            if reach.status != "ok" or reach.reorder_by is None or reach.reach_until is None:
                continue
            if (reach.reorder_by - today).days > REACH_REMINDER_DAYS:
                continue
            specs.append(
                ReminderSpec(
                    key=f"{MODULE}:reach:{supply.medication_id}",
                    title=t("reminders.reach", "de", name=supply.name, until=format_date(reach.reach_until, "de")),
                    due_at=_at(reach.reorder_by),
                    target=EntityRef(type="medication", id=supply.medication_id, label=supply.name),
                )
            )
        return specs


pharmacy_export = ModelExportProvider(module=MODULE, models=[PharmacyItem, PharmacyReceipt])


class PharmacySearch:
    module = MODULE

    def search(self, session: Session, query: str, person_id: str | None) -> list[SearchHit]:
        like = f"%{query}%"
        stmt = select(PharmacyItem).where(
            or_(PharmacyItem.name.ilike(like), PharmacyItem.pzn == query.strip(), PharmacyItem.location.ilike(like))
        )
        if person_id:
            stmt = stmt.where(or_(PharmacyItem.person_id == person_id, PharmacyItem.person_id.is_(None)))
        return [
            SearchHit(
                module=MODULE,
                type=ENTITY,
                id=i.id,
                person_id=i.person_id,
                title=_label(i),
                snippet=i.location,
                at=i.created_at,
                url=item_url(i.id),
                score=0.5 if i.status == "in_stock" else 0.2,
            )
            for i in session.scalars(stmt.limit(30))
        ]
