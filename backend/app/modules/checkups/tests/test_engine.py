"""Pure rule engine: boundaries, validity, sex filter, interval types (``today`` injected)."""

from __future__ import annotations

from datetime import date

import pytest

from app.modules.checkups.engine import EntryFact, PersonFacts, evaluate, evaluate_all, normalize_done_on
from app.modules.checkups.tests.helpers import entry, rule

CHECKUP_35 = rule("checkup_35", age={"min": 35}, interval={"type": "every_n_years", "years": 3})
CHECKUP_18_34 = rule("checkup_18_34", age={"min": 18, "max": 34}, interval={"type": "once"})
SKIN = rule("skin_cancer_35", age={"min": 35}, interval={"type": "calendar_year_gap", "calendar_years": 2})
COLONOSCOPY = rule("colonoscopy", age={"min": 50}, interval={"type": "every_n_years", "years": 10, "max_count": 2})
MAMMO = rule("mammo", sex="female", age={"min": 50, "max": 75}, interval={"type": "every_n_years", "years": 2})
DENTAL = rule("dental", age={"min": 18}, interval={"type": "per_calendar_year"})
DENTAL_CHILD = rule("dental_child", age={"min": 6, "max": 17}, interval={"type": "per_half_year"})
U4 = rule(
    "u4",
    interval={"type": "child_window"},
    window={"from": {"months": 2}, "to": {"months": 4}},
    tolerance={"from": {"months": 1}, "to": {"months": 4, "days": 15}},
)
J1 = rule("j1", interval={"type": "child_window"}, window={"from": {"years": 13}, "to": {"years": 14, "days": 1}})


def person(birth: date | None = date(1990, 6, 15), sex: str | None = "female") -> PersonFacts:
    return PersonFacts(birth_date=birth, sex=sex)


# --- age boundaries -----------------------------------------------------------------------------------


def test_birthday_today_starts_the_rule() -> None:
    before = evaluate(CHECKUP_35, person(), [], date(2025, 6, 14))
    assert (before.state, before.reason, before.next_due) == ("due_soon", "age_not_reached", date(2025, 6, 15))
    on_birthday = evaluate(CHECKUP_35, person(), [], date(2025, 6, 15))
    assert (on_birthday.state, on_birthday.reason, on_birthday.next_due) == ("due", "never_done", date(2025, 6, 15))
    far = evaluate(CHECKUP_35, person(), [], date(2024, 1, 1))
    assert far.state == "not_yet"


def test_once_window_boundaries() -> None:
    # 18-34 = from the 18th birthday up to the day before the 35th birthday
    assert evaluate(CHECKUP_18_34, person(), [], date(2008, 6, 14)).state in ("not_yet", "due_soon")
    due = evaluate(CHECKUP_18_34, person(), [], date(2025, 6, 14))
    assert (due.state, due.due_until, due.window_end) == ("due", date(2025, 6, 14), date(2025, 6, 14))
    passed = evaluate(CHECKUP_18_34, person(), [], date(2025, 6, 15))
    assert (passed.state, passed.reason) == ("not_applicable", "window_passed")


def test_once_done_before_the_window_does_not_count() -> None:
    at_17 = entry(date(2007, 6, 1))
    status = evaluate(CHECKUP_18_34, person(), [at_17], date(2010, 1, 1))
    assert (status.state, status.reason, status.entry_count) == ("due", "never_done", 0)
    in_window = entry(date(2012, 3, 3))
    done = evaluate(CHECKUP_18_34, person(), [at_17, in_window], date(2013, 1, 1))
    assert (done.state, done.last) == ("done_once", in_window)
    # still shown as done after the window passed
    assert evaluate(CHECKUP_18_34, person(), [in_window], date(2030, 1, 1)).state == "done_once"


def test_entry_precision_counts_when_any_day_is_inside_the_window() -> None:
    # turned 18 on 2008-06-15; "2008" (year precision) may have happened after the birthday
    status = evaluate(CHECKUP_18_34, person(), [entry(date(2008, 1, 1), "year")], date(2009, 1, 1))
    assert status.state == "done_once"
    assert normalize_done_on(date(2023, 5, 17), "month") == date(2023, 5, 1)
    assert normalize_done_on(date(2023, 5, 17), "year") == date(2023, 1, 1)
    assert EntryFact("x", date(2024, 2, 1), "month").period_end == date(2024, 2, 29)


# --- validity, sex, missing data ----------------------------------------------------------------------


def test_validity_window_and_start_unknown() -> None:
    future = rule("f", age={"min": 18}, interval={"type": "once"}, valid_from=date(2027, 1, 1))
    assert evaluate(future, person(), [], date(2026, 12, 31)).reason == "not_valid_yet"
    assert evaluate(future, person(), [], date(2027, 1, 1)).state == "due"
    expired = rule("x", age={"min": 18}, interval={"type": "once"}, valid_until=date(2026, 12, 31))
    assert evaluate(expired, person(), [], date(2026, 12, 31)).state == "due"
    assert evaluate(expired, person(), [], date(2027, 1, 1)).reason == "expired"
    pending = rule("p", age={"min": 18}, interval={"type": "once"}, start_unknown=True)
    status = evaluate(pending, person(), [], date(2026, 12, 3))
    assert (status.state, status.reason, status.applicable) == ("not_applicable", "start_unknown", False)


def test_sex_filter_and_missing_birth_date() -> None:
    today = date(2026, 12, 3)
    old = date(1960, 1, 1)
    assert evaluate(MAMMO, person(old, "female"), [], today).state == "due"
    assert evaluate(MAMMO, person(old, "male"), [], today).reason == "sex_mismatch"
    assert evaluate(MAMMO, person(old, None), [], today).reason == "sex_missing"
    assert evaluate(MAMMO, person(old, "unspecified"), [], today).reason == "sex_missing"
    missing = evaluate(CHECKUP_35, person(None), [entry(date(2020, 1, 1))], today)
    assert (missing.state, missing.reason, missing.entry_count) == ("not_applicable", "birth_date_missing", 1)
    assert evaluate(U4, person(None), [], today).reason == "birth_date_missing"


# --- every_n_years -------------------------------------------------------------------------------------


def test_every_n_years_states_and_precision() -> None:
    last = entry(date(2023, 5, 1), "month")
    p = person(date(1980, 1, 1))
    ok = evaluate(CHECKUP_35, p, [last], date(2025, 1, 1))
    assert (ok.state, ok.next_due, ok.next_due_precision, ok.reason) == (
        "ok",
        date(2026, 5, 1),
        "month",
        "interval_running",
    )
    assert evaluate(CHECKUP_35, p, [last], date(2026, 4, 1)).state == "due_soon"
    due = evaluate(CHECKUP_35, p, [last], date(2026, 5, 1))
    assert (due.state, due.reason) == ("due", "interval_elapsed")


def test_colonoscopy_max_count() -> None:
    p = person(date(1960, 1, 1), "male")
    first = entry(date(2012, 3, 1))
    assert evaluate(COLONOSCOPY, p, [first], date(2021, 1, 1)).next_due == date(2022, 3, 1)
    assert evaluate(COLONOSCOPY, p, [first], date(2023, 1, 1)).state == "due"
    second = entry(date(2023, 2, 1))
    done = evaluate(COLONOSCOPY, p, [first, second], date(2026, 1, 1))
    assert (done.state, done.reason, done.params) == ("done_once", "max_count_reached", {"max_count": "2"})


def test_every_n_years_window_end() -> None:
    p = person(date(1951, 3, 1), "female")  # 75 until 2027-02-28
    near_end = evaluate(MAMMO, p, [entry(date(2025, 6, 1))], date(2026, 1, 1))
    assert (near_end.state, near_end.reason, near_end.next_due) == ("ok", "window_ends", None)
    passed = evaluate(MAMMO, p, [entry(date(2025, 6, 1))], date(2027, 3, 1))
    assert (passed.state, passed.reason) == ("not_applicable", "window_passed")


# --- calendar_year_gap (Hautkrebs-Screening, KFE-RL §29) -------------------------------------------


@pytest.mark.parametrize(
    ("last", "expected"),
    [
        (date(2024, 12, 31), date(2026, 1, 1)),
        (date(2025, 1, 1), date(2027, 1, 1)),
        (date(2024, 6, 1), date(2026, 1, 1)),
    ],
)
def test_calendar_year_gap_next_due(last: date, expected: date) -> None:
    status = evaluate(SKIN, person(date(1970, 1, 1)), [entry(last)], date(2025, 3, 1))
    assert status.next_due == expected
    assert status.next_due_precision == "month"


def test_calendar_year_gap_edges() -> None:
    p = person(date(1970, 1, 1))
    last = [entry(date(2024, 12, 31))]
    assert evaluate(SKIN, p, last, date(2025, 12, 31)).state == "due_soon"  # one day before 01.01.2026
    assert evaluate(SKIN, p, last, date(2026, 1, 1)).state == "due"
    assert evaluate(SKIN, p, last, date(2025, 6, 1)).state == "ok"


def test_calendar_year_gap_without_previous_screening_turning_35_mid_year() -> None:
    p = person(date(1991, 7, 15))  # 35 on 2026-07-15
    before = evaluate(SKIN, p, [], date(2026, 7, 14))
    assert (before.state, before.next_due, before.next_due_precision) == ("due_soon", date(2026, 7, 15), "day")
    on = evaluate(SKIN, p, [], date(2026, 7, 15))
    assert (on.state, on.reason) == ("due", "never_done")
    # a screening at 34 does not count (entitlement starts at 35)
    early = evaluate(SKIN, p, [entry(date(2026, 3, 1))], date(2026, 8, 1))
    assert (early.state, early.next_due, early.entry_count) == ("due", date(2026, 7, 15), 0)


# --- per period ------------------------------------------------------------------------------------------


def test_per_calendar_year() -> None:
    p = person(date(1990, 1, 1))
    done = evaluate(DENTAL, p, [entry(date(2026, 2, 3))], date(2026, 12, 3))
    assert (done.state, done.next_due, done.reason) == ("ok", date(2027, 1, 1), "done_this_period")
    open_ = evaluate(DENTAL, p, [entry(date(2025, 11, 3))], date(2026, 12, 3))
    assert (open_.state, open_.next_due, open_.due_until) == ("due", date(2026, 1, 1), date(2026, 12, 31))
    assert evaluate(DENTAL, p, [entry(date(2026, 1, 1), "year")], date(2026, 12, 3)).state == "ok"


def test_per_half_year() -> None:
    p = person(date(2015, 3, 1))
    h1 = [entry(date(2026, 2, 3))]
    assert evaluate(DENTAL_CHILD, p, h1, date(2026, 5, 1)).state == "ok"
    second = evaluate(DENTAL_CHILD, p, h1, date(2026, 8, 1))
    assert (second.state, second.next_due, second.due_until) == ("due", date(2026, 7, 1), date(2026, 12, 31))
    # age 18 ends the child rule
    assert evaluate(DENTAL_CHILD, p, [], date(2033, 3, 1)).reason == "window_passed"


# --- child windows -------------------------------------------------------------------------------------


def test_child_window_past_present_future() -> None:
    p = person(date(2026, 1, 10))
    # window 2026-03-10 .. 2026-05-09, tolerance 2026-02-10 .. 2026-05-24
    assert evaluate(U4, p, [], date(2026, 1, 10)).state == "due_soon"  # window starts in 59 days
    early = evaluate(U4, p, [], date(2026, 2, 15))
    assert (early.state, early.reason, early.next_due) == ("due_soon", "tolerance_early", date(2026, 3, 10))
    open_ = evaluate(U4, p, [], date(2026, 4, 1))
    assert (open_.state, open_.reason, open_.due_until) == ("due", "window_open", date(2026, 5, 9))
    tolerance = evaluate(U4, p, [], date(2026, 5, 15))
    assert (tolerance.state, tolerance.reason, tolerance.due_until) == ("due", "tolerance_open", date(2026, 5, 24))
    passed = evaluate(U4, p, [], date(2026, 5, 25))
    assert (passed.state, passed.reason) == ("not_applicable", "window_passed")
    done = evaluate(U4, p, [entry(date(2026, 3, 20))], date(2026, 12, 1))
    assert (done.state, done.next_due, done.window_start) == ("done_once", None, date(2026, 3, 10))


def test_j1_future_and_no_tolerance() -> None:
    p = person(date(2016, 3, 21))
    status = evaluate(J1, p, [], date(2026, 12, 3))
    assert (status.state, status.next_due, status.window_end) == ("not_yet", date(2029, 3, 21), date(2030, 3, 21))
    assert evaluate(J1, p, [], date(2030, 3, 22)).reason == "window_passed"


def test_evaluate_all_sorts_due_first() -> None:
    p = person(date(1980, 1, 1))
    results = evaluate_all(
        [CHECKUP_18_34, DENTAL, CHECKUP_35],
        p,
        {"dental": [entry(date(2026, 2, 1))], "checkup_35": [entry(date(2020, 1, 1))]},
        date(2026, 12, 3),
    )
    assert [(r.id, s.state) for r, s in results] == [
        ("checkup_35", "due"),
        ("dental", "ok"),
        ("checkup_18_34", "not_applicable"),
    ]
