"""Expiry, schedule and Reichweite arithmetic (pure functions)."""

from __future__ import annotations

from datetime import date
from fractions import Fraction

import pytest

from app.modules.medcommon.expiry import (
    ExpiryError,
    add_months,
    century_year,
    effective_expiry,
    expiry_state,
    parse_expiry_text,
    parse_yymmdd,
)
from app.modules.medcommon.models import MedicationSupply
from app.modules.medcommon.schedule import daily_amount, parse_dose, schedule_label
from app.modules.medcommon.supply import compute_reach
from app.modules.medcommon.units import bmp_unit_text, normalize_unit

TODAY = date(2026, 12, 3)

# --- expiry ------------------------------------------------------------------------------------------


def test_parse_yymmdd() -> None:
    assert parse_yymmdd("270331", TODAY) == (date(2027, 3, 31), "day")
    assert parse_yymmdd("270300", TODAY) == (date(2027, 3, 31), "month")
    assert parse_yymmdd("270200", TODAY) == (date(2027, 2, 28), "month")
    assert parse_yymmdd("280229", TODAY) == (date(2028, 2, 29), "day")
    for bad in ("270229", "271301", "270001", "2703", "27033a"):
        with pytest.raises(ExpiryError):
            parse_yymmdd(bad, TODAY)


def test_century_sliding_window() -> None:
    assert century_year(27, TODAY) == 2027
    assert century_year(76, TODAY) == 2076  # +50
    assert century_year(77, TODAY) == 1977  # +51 -> previous century
    assert century_year(98, date(2051, 1, 1)) == 2098


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Verw. bis 03/2027", (date(2027, 3, 31), "month")),
        ("verwendbar bis: 03.2027", (date(2027, 3, 31), "month")),
        ("EXP 2027-03", (date(2027, 3, 31), "month")),
        ("EXP 2027-03-15", (date(2027, 3, 15), "day")),
        ("31.03.2027", (date(2027, 3, 31), "day")),
        ("03/27", (date(2027, 3, 31), "month")),
        ("keine Angabe", None),
        (None, None),
    ],
)
def test_parse_expiry_text(text: str | None, expected: tuple[date, str] | None) -> None:
    assert parse_expiry_text(text, TODAY) == expected


def test_effective_expiry_after_opening() -> None:
    assert effective_expiry(date(2027, 3, 31)) == (date(2027, 3, 31), "printed")
    assert effective_expiry(date(2027, 3, 31), date(2026, 12, 1), 28) == (date(2026, 12, 29), "opened")
    assert effective_expiry(date(2027, 1, 10), date(2026, 12, 1), 180) == (date(2027, 1, 10), "printed")
    assert effective_expiry(None, date(2026, 12, 1), 10) == (date(2026, 12, 11), "opened")
    assert effective_expiry(None, date(2026, 12, 1), None) == (None, None)


def test_expiry_state_boundaries() -> None:
    assert expiry_state(None, TODAY) == "unknown"
    assert expiry_state(date(2026, 12, 2), TODAY) == "expired"
    assert expiry_state(TODAY, TODAY) == "soon"  # last day of use is today
    assert expiry_state(add_months(TODAY, 3), TODAY) == "soon"  # exactly 3 months -> still "≤ 3 Monate"
    assert expiry_state(date(2027, 3, 4), TODAY) == "ok"
    assert add_months(date(2026, 11, 30), 3) == date(2027, 2, 28)


# --- schedule ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1", Fraction(1)),
        ("1/2", Fraction(1, 2)),
        ("½", Fraction(1, 2)),
        ("0,5", Fraction(1, 2)),
        ("1 ½", Fraction(3, 2)),
        ("1 1/2", Fraction(3, 2)),
        ("", Fraction(0)),
        (None, Fraction(0)),
        ("-", Fraction(0)),
        ("1-2", None),
        ("bei Bedarf", None),
    ],
)
def test_parse_dose(text: str | None, expected: Fraction | None) -> None:
    assert parse_dose(text) == expected


def test_daily_amount_and_label() -> None:
    assert daily_amount("1", "0", "1", "0") == 2
    assert daily_amount("1/2", None, "1/2", None) == 1
    assert daily_amount("1", "0", "0", "0", weekday=1) == pytest.approx(1 / 7)
    assert daily_amount("0", "0", "0", "0") is None
    assert daily_amount("1-2", "0", "0", "0") is None
    assert schedule_label("1", None, "1/2", "") == "1-0-1/2-0"


def test_units() -> None:
    assert normalize_unit("Tabletten") == normalize_unit("Stück") == normalize_unit("Stk.") == "piece"
    assert normalize_unit("Hübe") == normalize_unit("Hub") == "puff"
    assert normalize_unit("Pipette") == "pipette"
    assert normalize_unit("  ") is None
    assert bmp_unit_text("1") == "Stück" and bmp_unit_text("p") == "IE" and bmp_unit_text("zz") is None


# --- reach -------------------------------------------------------------------------------------------


def supply(**fields: object) -> MedicationSupply:
    values: dict[str, object] = {
        "medication_id": "m1",
        "person_id": "p1",
        "name": "Testmittel",
        "status": "active",
        "as_needed": False,
        "daily_amount": 2.0,
        "dose_unit": "Stück",
        "stock_by_unit": {"piece": 30.0},
        "stock_counted_on": date(2026, 12, 1),
        "stock_item_count": 2,
    }
    values.update(fields)
    return MedicationSupply(**values)


def test_reach_ok() -> None:
    reach = compute_reach(supply(), lead_days=7)
    assert reach.status == "ok" and reach.days == 15
    assert reach.reach_until == date(2026, 12, 16) and reach.reorder_by == date(2026, 12, 9)


def test_reach_fraction_and_weekly() -> None:
    assert compute_reach(supply(daily_amount=1.5, stock_by_unit={"piece": 10.0})).days == 6
    weekly = compute_reach(supply(daily_amount=1 / 7, stock_by_unit={"piece": 4.0}))
    assert weekly.days == 28


@pytest.mark.parametrize(
    ("fields", "status"),
    [
        ({"status": "paused"}, "inactive"),
        ({"as_needed": True}, "as_needed"),
        ({"daily_amount": None}, "no_schedule"),
        ({"stock_by_unit": {}}, "no_stock"),
        ({"stock_counted_on": None}, "no_stock"),
        ({"dose_unit": "ml"}, "unit_mismatch"),
    ],
)
def test_reach_states(fields: dict[str, object], status: str) -> None:
    assert compute_reach(supply(**fields)).status == status
