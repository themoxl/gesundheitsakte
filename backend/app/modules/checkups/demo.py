"""Fictional demo data for the checkups module ("Familie Beispiel"). Never real health data.

Called by ``app seed-demo`` (agent H) via importlib. Adds entries relative to ``today`` (adults) or to the
children's dates of birth (U-Untersuchungen). Does not commit; missing person keys are skipped.
"""

from __future__ import annotations

import datetime

from dateutil.relativedelta import relativedelta
from sqlalchemy.orm import Session

from app.core.persons.models import Person
from app.modules.checkups.engine import Precision, normalize_done_on
from app.modules.checkups.models import CheckupEntry

# Fallback dates of birth of the demo family (used when the person has none)
DEMO_BIRTH = {
    "mara": datetime.date(1984, 5, 14),
    "jonas": datetime.date(1981, 9, 2),
    "lina": datetime.date(2016, 3, 21),
    "paul": datetime.date(2023, 11, 8),
}
# Age at which the fictional U-Untersuchungen took place (inside the catalog windows)
CHILD_EXAMS: tuple[tuple[str, relativedelta], ...] = (
    ("u1", relativedelta()),
    ("u2", relativedelta(days=4)),
    ("u3", relativedelta(weeks=4)),
    ("u4", relativedelta(months=3)),
    ("u5", relativedelta(months=6)),
    ("u6", relativedelta(months=10, days=10)),
    ("u7", relativedelta(months=22)),
    ("u7a", relativedelta(months=34, days=5)),
    ("u8", relativedelta(months=46, days=10)),
    ("u9", relativedelta(months=61)),
)
PEDIATRICIAN = "Kinderarztpraxis Dr. Beispiel"
FAMILY_DOCTOR = "Hausarztpraxis am Musterplatz"
DENTIST = "Zahnarztpraxis Lächeln & Co."


def _add(
    session: Session,
    person_id: str,
    rule_id: str | None,
    done_on: datetime.date,
    *,
    precision: Precision = "day",
    provider: str | None = None,
    title: str | None = None,
    notes: str | None = None,
) -> None:
    session.add(
        CheckupEntry(
            person_id=person_id,
            rule_id=rule_id,
            title=title,
            done_on=normalize_done_on(done_on, precision),
            precision=precision,
            provider_name=provider,
            notes=notes,
        )
    )


def _birth(session: Session, key: str, person_id: str) -> datetime.date:
    person = session.get(Person, person_id)
    return (person.birth_date if person is not None else None) or DEMO_BIRTH[key]


def _dental_years(session: Session, person_id: str, today: datetime.date, years: int, skip: set[int]) -> None:
    for offset in range(years, 0, -1):
        year = today.year - offset
        if year in skip:
            continue
        precision: Precision = "month" if offset > 3 else "day"
        _add(
            session,
            person_id,
            "dental_adult",
            datetime.date(year, 3 + offset % 6, 12),
            precision=precision,
            provider=DENTIST,
        )


def _children(session: Session, person_id: str, birth: datetime.date, today: datetime.date) -> None:
    """All U-Untersuchungen whose date has passed - except a very recent one (shows a window still open)."""
    for rule_id, age in CHILD_EXAMS:
        when = birth + age
        if when > today:
            break
        if (today - when).days < 120 and rule_id != "u1":
            continue  # not recorded yet -> "laut Katalog Zeitraum bis …"
        precision: Precision = "day" if (today - when).days < 5 * 365 else "month"
        _add(session, person_id, rule_id, when, precision=precision, provider=PEDIATRICIAN)


def seed_demo(session: Session, persons: dict[str, str], today: datetime.date) -> None:
    """Create fictional checkup entries for the demo family. Must not commit."""
    if pid := persons.get("jonas"):
        _add(session, pid, "checkup_35", today - relativedelta(years=2, months=1), provider=FAMILY_DOCTOR)
        _add(
            session,
            pid,
            "checkup_35",
            today - relativedelta(years=5, months=2),
            precision="month",
            provider=FAMILY_DOCTOR,
        )
        _add(
            session,
            pid,
            "skin_cancer_35",
            today - relativedelta(years=1, months=4),
            provider="Hautarztpraxis Beispielstadt",
        )
        _dental_years(session, pid, today, 6, skip=set())
        _add(session, pid, "dental_adult", today - relativedelta(months=2), provider=DENTIST)

    if pid := persons.get("mara"):
        _add(
            session,
            pid,
            "skin_cancer_35",
            today - relativedelta(years=3, months=6),
            precision="month",
            provider="Hautarztpraxis Beispielstadt",
        )
        _add(session, pid, "checkup_35", today - relativedelta(years=4), precision="month", provider=FAMILY_DOCTOR)
        _add(session, pid, "checkup_18_34", datetime.date(2012, 6, 1), precision="year", provider=FAMILY_DOCTOR)
        _dental_years(session, pid, today, 9, skip={today.year - 4})  # one gap -> tolerated in the Bonusheft
        _add(
            session,
            pid,
            None,
            today - relativedelta(months=8),
            title="Augenärztliche Kontrolle",
            provider="Augenpraxis Beispiel",
        )

    if pid := persons.get("lina"):
        birth = _birth(session, "lina", pid)
        _children(session, pid, birth, today)
        for months_back in (4, 10, 16, 22):  # half-yearly dental check-ups (Individualprophylaxe)
            _add(session, pid, "dental_child", today - relativedelta(months=months_back), provider=DENTIST)

    if pid := persons.get("paul"):
        _children(session, pid, _birth(session, "paul", pid), today)
