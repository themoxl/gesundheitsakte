"""Demo data for the fictional family "Familie Beispiel" (purely made up, no real values).

``seed_demo(session, persons, today)`` is discovered by agent H's ``app seed-demo`` command. It adds several
years of lab reports for ``mara`` and ``jonas`` and a few small ones for ``lina``; dates are relative to
``today``. Idempotent via ``source_ref``; codes missing from the catalog are skipped; never commits.
"""

from __future__ import annotations

import math
import random
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.persons.models import Person
from app.db import utcnow
from app.modules.labs.models import LabReport
from app.modules.labs.service import lab_codes, prepare_value, update_report_dates, write_value

LAB_A = "Labor Beispielstadt (fiktiv)"
LAB_B = "Praxislabor Musterweg (fiktiv)"

# code -> (printed unit, printed reference) of the fictional labs
ADULT_F = {
    "hb": ("g/dl", "12,0 - 16,0"),
    "hct": ("%", "36 - 46"),
    "rbc": ("Mio/µl", "3,9 - 5,2"),
    "mcv": ("fl", "80 - 96"),
    "mch": ("pg", "27 - 33"),
    "mchc": ("g/dl", "32 - 36"),
    "wbc": ("Tsd/µl", "4,0 - 10,0"),
    "plt": ("Tsd/µl", "150 - 400"),
    "neut_abs": ("Tsd/µl", "1,8 - 7,7"),
    "lymph_abs": ("Tsd/µl", "1,0 - 4,8"),
    "sodium": ("mmol/l", "135 - 145"),
    "potassium": ("mmol/l", "3,5 - 5,1"),
    "calcium": ("mmol/l", "2,15 - 2,55"),
    "creatinine": ("mg/dl", "0,5 - 0,9"),
    "egfr": ("ml/min/1,73m²", "> 90"),
    "uric_acid": ("mg/dl", "2,4 - 5,7"),
    "ast": ("U/l", "< 35"),
    "alt": ("U/l", "< 35"),
    "ggt": ("U/l", "< 40"),
    "alp": ("U/l", "35 - 105"),
    "bilirubin_total": ("mg/dl", "< 1,2"),
    "cholesterol_total": ("mg/dl", "< 200"),
    "hdl": ("mg/dl", "> 45"),
    "ldl": ("mg/dl", "< 116"),
    "triglycerides": ("mg/dl", "< 150"),
    "glucose_fasting": ("mg/dl", "70 - 99"),
    "hba1c": ("%", "4,0 - 5,6"),
    "tsh": ("mU/l", "0,4 - 4,0"),
    "ft4": ("ng/dl", "0,9 - 1,7"),
    "ferritin": ("ng/ml", "15 - 150"),
    "vitamin_d25": ("ng/ml", "30 - 100"),
    "vitamin_b12": ("pg/ml", "197 - 771"),
    "crp": ("mg/l", "< 5,0"),
}
ADULT_M = {
    **ADULT_F,
    "hb": ("g/dl", "13,5 - 17,5"),
    "hct": ("%", "40 - 52"),
    "rbc": ("Mio/µl", "4,3 - 5,9"),
    "creatinine": ("mg/dl", "0,7 - 1,2"),
    "uric_acid": ("mg/dl", "3,4 - 7,0"),
    "ast": ("U/l", "< 50"),
    "alt": ("U/l", "< 50"),
    "ggt": ("U/l", "< 60"),
    "alp": ("U/l", "40 - 130"),
    "hdl": ("mg/dl", "> 40"),
    "ferritin": ("ng/ml", "30 - 400"),
}
CHILD = {
    "hb": ("g/dl", "11,5 - 15,5"),
    "wbc": ("Tsd/µl", "4,5 - 13,5"),
    "plt": ("Tsd/µl", "150 - 450"),
    "ferritin": ("ng/ml", "10 - 140"),
    "crp": ("mg/l", "< 5,0"),
}

# typical (made-up) baselines; per-person drift / seasonality below
BASE = {
    "hb": 13.4,
    "hct": 40.5,
    "rbc": 4.5,
    "mcv": 89,
    "mch": 29.6,
    "mchc": 33.4,
    "wbc": 6.2,
    "plt": 265,
    "neut_abs": 3.6,
    "lymph_abs": 1.9,
    "sodium": 140,
    "potassium": 4.3,
    "calcium": 2.36,
    "creatinine": 0.8,
    "egfr": 98,
    "uric_acid": 4.6,
    "ast": 22,
    "alt": 21,
    "ggt": 22,
    "alp": 68,
    "bilirubin_total": 0.6,
    "cholesterol_total": 192,
    "hdl": 58,
    "ldl": 108,
    "triglycerides": 105,
    "glucose_fasting": 88,
    "hba1c": 5.2,
    "tsh": 2.0,
    "ft4": 1.25,
    "ferritin": 60,
    "vitamin_d25": 31,
    "vitamin_b12": 420,
    "crp": 1.2,
}
DECIMALS = {
    "hb": 1,
    "hct": 1,
    "rbc": 2,
    "mcv": 0,
    "mch": 1,
    "mchc": 1,
    "wbc": 1,
    "plt": 0,
    "neut_abs": 2,
    "lymph_abs": 2,
    "sodium": 0,
    "potassium": 1,
    "calcium": 2,
    "creatinine": 2,
    "egfr": 0,
    "uric_acid": 1,
    "ast": 0,
    "alt": 0,
    "ggt": 0,
    "alp": 0,
    "bilirubin_total": 1,
    "cholesterol_total": 0,
    "hdl": 0,
    "ldl": 0,
    "triglycerides": 0,
    "glucose_fasting": 0,
    "hba1c": 1,
    "tsh": 2,
    "ft4": 2,
    "ferritin": 0,
    "vitamin_d25": 0,
    "vitamin_b12": 0,
    "crp": 1,
}


def _fmt(value: float, decimals: int) -> str:
    text = f"{value:.{decimals}f}"
    return text.replace(".", ",")


def _season(day: date) -> float:
    """+1 in late summer, -1 in late winter (for vitamin D)."""
    return math.cos((day.timetuple().tm_yday - 230) / 365.0 * 2 * math.pi)


def _mara(code: str, day: date, years_ago: float, rng: random.Random) -> float:
    value = BASE[code] * (1 + rng.uniform(-0.04, 0.04))
    if code == "ferritin":
        value = 14 + 8 * rng.random() + years_ago * 1.2  # varies around the lower printed limit
    if code == "vitamin_d25":
        value = 27 + 11 * _season(day) + rng.uniform(-3, 3)
    if code == "hb":
        value = 12.9 + rng.uniform(-0.5, 0.5)
    if code == "tsh":
        value = 2.4 + rng.uniform(-0.6, 0.6)
    return value


def _jonas(code: str, day: date, years_ago: float, rng: random.Random) -> float:
    value = BASE[code] * (1 + rng.uniform(-0.04, 0.04))
    trend = max(0.0, 6 - years_ago)  # 0 six years ago -> 6 today
    if code == "hb":
        value = 15.1 + rng.uniform(-0.4, 0.4)
    if code == "ldl":
        value = 132 + trend * 4 + rng.uniform(-5, 5)
    if code == "cholesterol_total":
        value = 205 + trend * 4 + rng.uniform(-6, 6)
    if code == "hdl":
        value = 44 + rng.uniform(-3, 3)
    if code == "triglycerides":
        value = 140 + trend * 6 + rng.uniform(-15, 15)
    if code == "glucose_fasting":
        value = 92 + trend * 1.6 + rng.uniform(-3, 3)
    if code == "hba1c":
        value = 5.3 + trend * 0.07 + rng.uniform(-0.05, 0.05)
    if code in ("alt", "ggt"):
        value = BASE[code] * 1.6 + rng.uniform(-4, 4)
    if code == "uric_acid":
        value = 6.1 + rng.uniform(-0.4, 0.4)
    if code == "creatinine":
        value = 1.0 + rng.uniform(-0.08, 0.08)
    if code == "ferritin":
        value = 180 + rng.uniform(-30, 30)
    return value


def _lina(code: str, day: date, years_ago: float, rng: random.Random) -> float:
    child = {"hb": 12.6, "wbc": 7.8, "plt": 310, "ferritin": 32, "crp": 0.8}
    return child[code] * (1 + rng.uniform(-0.05, 0.05))


def _report(
    session: Session,
    person: Person,
    key: str,
    day: date,
    lab: str,
    values: list[tuple[str, str, str | None, str | None]],
    *,
    verified: bool = True,
) -> None:
    source_ref = f"demo:{key}"
    if session.scalar(select(LabReport.id).where(LabReport.person_id == person.id, LabReport.source_ref == source_ref)):
        return
    codes = lab_codes(session)
    usable = [v for v in values if v[0] in codes]
    if not usable:
        return
    report = LabReport(
        person_id=person.id, lab_name=lab, reported_at=day + timedelta(days=1), source="demo", source_ref=source_ref
    )
    session.add(report)
    session.flush()
    now = utcnow()
    for code, raw_value, unit, reference in usable:
        prepared = prepare_value(
            session,
            codes,
            raw_name=codes[code].name("de"),
            value=raw_value,
            unit=unit,
            reference=reference,
            code=code,
            code_source="user",
        )
        write_value(
            session,
            person_id=person.id,
            prepared=prepared,
            day=day,
            source="demo",
            source_ref=f"demo:{key}:{code}",
            verified_at=now if verified else None,
            report=report,
            raw_name=codes[code].name("de"),
            raw_value=raw_value,
            raw_unit=unit,
            raw_reference=reference,
        )
    session.flush()
    update_report_dates(session, report)


def _series(
    session: Session,
    person: Person,
    key: str,
    days: list[date],
    today: date,
    ranges: dict[str, tuple[str, str]],
    model,
    codes_for_day,
) -> None:
    for index, day in enumerate(days):
        rng = random.Random(f"{key}-{day.isoformat()}")
        years_ago = (today - day).days / 365.25
        lab = LAB_B if index % 4 == 3 else LAB_A
        values = []
        for code in codes_for_day(index, day):
            unit, reference = ranges[code]
            value = model(code, day, years_ago, rng)
            values.append((code, _fmt(max(value, 0.01), DECIMALS.get(code, 1)), unit, reference))
        _report(session, person, f"{key}:{day.isoformat()}", day, lab, values)


def seed_demo(session: Session, persons: dict[str, str], today: date) -> None:
    """Create purely fictional lab history. Must not commit. Tolerates being called on an empty module."""
    full_panel = list(ADULT_F)

    mara = session.get(Person, persons["mara"]) if "mara" in persons else None
    if mara is not None:
        days = [date(today.year - y, 3, 10 + y) for y in range(6, 0, -1)]
        days += [today - timedelta(days=200), today - timedelta(days=40)]
        days = sorted(d for d in days if d < today)

        def mara_codes(index: int, day: date) -> list[str]:
            if index % 2 == 1:
                return ["hb", "hct", "rbc", "mcv", "mch", "mchc", "wbc", "plt", "ferritin", "vitamin_d25", "tsh", "crp"]
            return full_panel

        _series(session, mara, "mara", days, today, ADULT_F, _mara, mara_codes)
        infection_day = today - timedelta(days=430)
        _report(
            session,
            mara,
            f"mara:infekt:{infection_day.isoformat()}",
            infection_day,
            LAB_B,
            [
                ("crp", "18,4", "mg/l", "< 5,0"),
                ("wbc", "11,2", "Tsd/µl", "4,0 - 10,0"),
                ("neut_abs", "8,3", "Tsd/µl", "1,8 - 7,7"),
                ("lymph_abs", "1,6", "Tsd/µl", "1,0 - 4,8"),
            ],
        )
        pending_day = today - timedelta(days=6)
        _report(
            session,
            mara,
            f"mara:offen:{pending_day.isoformat()}",
            pending_day,
            LAB_A,
            [
                ("ferritin", "19", "ng/ml", "15 - 150"),
                ("hb", "12,7", "g/dl", "12,0 - 16,0"),
                ("vitamin_d25", "21", "ng/ml", "30 - 100"),
            ],
            verified=False,
        )

    jonas = session.get(Person, persons["jonas"]) if "jonas" in persons else None
    if jonas is not None:
        days = sorted(d for d in (date(today.year - y, 5, 20 - y) for y in range(7, 0, -1)) if d < today)
        days.append(today - timedelta(days=75))

        def jonas_codes(index: int, day: date) -> list[str]:
            return full_panel

        _series(session, jonas, "jonas", days, today, ADULT_M, _jonas, jonas_codes)
        other_day = today - timedelta(days=300)
        _report(
            session,
            jonas,
            f"jonas:extern:{other_day.isoformat()}",
            other_day,
            "Klinik Beispielhausen, Zentrallabor (fiktiv)",
            [
                ("glucose_fasting", "5,9", "mmol/l", "3,9 - 5,5"),
                ("ldl", "3,9", "mmol/l", "< 3,0"),
                ("hdl", "1,1", "mmol/l", "> 1,0"),
                ("cholesterol_total", "5,8", "mmol/l", "< 5,2"),
                ("triglycerides", "1,9", "mmol/l", "< 1,7"),
                ("creatinine", "88", "µmol/l", "62 - 106"),
            ],
        )

    lina = session.get(Person, persons["lina"]) if "lina" in persons else None
    if lina is not None:
        days = [today - timedelta(days=760), today - timedelta(days=120)]

        def lina_codes(index: int, day: date) -> list[str]:
            return ["hb", "wbc", "plt", "ferritin", "crp"] if index else ["hb", "wbc", "plt"]

        _series(session, lina, "lina", days, today, CHILD, _lina, lina_codes)
