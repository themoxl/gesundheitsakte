"""Pure rule engine: catalog rule + person facts + entries + ``today`` -> status. No database, no clock.

States (record only, never alarm): ``due`` (laut Katalog fällig, shown in warn tone with text),
``due_soon`` (fällig within ``soon_days``), ``ok`` (done, next one later), ``not_yet`` (age/window not
reached), ``done_once`` (one-time rule done or ``max_count`` reached), ``not_applicable`` (sex, validity,
window passed, missing data - see ``reason``).

Date semantics:
* ``age {min, max}`` = completed years, both inclusive -> window ``[birth + min y, birth + (max + 1) y)``.
* Entries carry a ``precision`` (day | month | year); ``done_on`` is the first day of the period. An entry
  counts for a window when any day of its period lies inside the window.
* ``due_until`` and ``window_end`` are inclusive last days (for display).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Literal

from dateutil.relativedelta import relativedelta

from app.modules.checkups.catalog import (
    CalendarYearGapInterval,
    CatalogRule,
    ChildWindowInterval,
    EveryNYearsInterval,
    OnceInterval,
    PerCalendarYearInterval,
    PerHalfYearInterval,
)

Precision = Literal["day", "month", "year"]
State = Literal["ok", "due_soon", "due", "not_yet", "done_once", "not_applicable"]
STATES: tuple[State, ...] = ("due", "due_soon", "ok", "not_yet", "done_once", "not_applicable")
SOON_DAYS = 60

# Reason codes (frontend i18n ``checkups:reasons.<code>``, backend ``reason.<code>``)
REASONS = (
    "birth_date_missing",
    "sex_missing",
    "sex_mismatch",
    "not_valid_yet",
    "expired",
    "start_unknown",
    "age_not_reached",
    "window_passed",
    "never_done",
    "interval_elapsed",
    "interval_running",
    "window_ends",
    "max_count_reached",
    "done_in_window",
    "done_this_period",
    "due_this_period",
    "window_open",
    "tolerance_open",
    "tolerance_early",
)


@dataclass(frozen=True)
class EntryFact:
    id: str
    done_on: date
    precision: Precision = "day"

    @property
    def period_end(self) -> date:
        """Last day the entry may have happened on (precision-aware)."""
        if self.precision == "year":
            return date(self.done_on.year, 12, 31)
        if self.precision == "month":
            return self.done_on + relativedelta(day=31)
        return self.done_on


@dataclass(frozen=True)
class PersonFacts:
    birth_date: date | None
    sex: str | None  # female | male | unspecified | None


@dataclass
class RuleStatus:
    rule_id: str
    state: State
    reason: str
    last: EntryFact | None = None
    entry_count: int = 0  # entries that count for this rule (inside its window)
    next_due: date | None = None
    next_due_precision: Precision = "day"
    due_until: date | None = None
    window_start: date | None = None
    window_end: date | None = None  # inclusive
    params: dict[str, str] = field(default_factory=dict)

    @property
    def applicable(self) -> bool:
        return self.state != "not_applicable"


def normalize_done_on(value: date, precision: Precision) -> date:
    """Store the first day of the period: month -> day 1, year -> 1 January."""
    if precision == "year":
        return date(value.year, 1, 1)
    if precision == "month":
        return value.replace(day=1)
    return value


def age_window(rule: CatalogRule, birth: date) -> tuple[date | None, date | None]:
    """``(start, end_exclusive)`` of the rule's age range or child window for ``birth``."""
    item = rule.rule
    if item.window is not None:
        return item.window.dates(birth)
    if item.age is None:
        return None, None
    start = birth + relativedelta(years=item.age.min) if item.age.min is not None else None
    end = birth + relativedelta(years=item.age.max + 1) if item.age.max is not None else None
    return start, end


def _inclusive(end_exclusive: date | None) -> date | None:
    return end_exclusive - timedelta(days=1) if end_exclusive is not None else None


def _later(a: date | None, b: date | None) -> date | None:
    if a is None:
        return b
    if b is None:
        return a
    return max(a, b)


def _classify(
    status: RuleStatus,
    candidate: date,
    today: date,
    soon_days: int,
    *,
    has_last: bool,
    due_reason: str,
    future_reason: str,
) -> RuleStatus:
    status.next_due = candidate
    if candidate <= today:
        status.state, status.reason = "due", due_reason
    elif (candidate - today).days <= soon_days:
        status.state, status.reason = "due_soon", future_reason
    else:
        status.state, status.reason = ("ok" if has_last else "not_yet"), future_reason
    return status


def evaluate(
    rule: CatalogRule,
    person: PersonFacts,
    entries: Sequence[EntryFact],
    today: date,
    *,
    soon_days: int = SOON_DAYS,
) -> RuleStatus:
    """Status of one rule for one person. ``entries`` = entries recorded for this rule (any order)."""
    item = rule.rule
    ordered = sorted(entries, key=lambda e: e.done_on, reverse=True)
    status = RuleStatus(rule_id=item.id, state="not_applicable", reason="start_unknown")

    if item.start_unknown:
        return status
    if rule.valid_from and today < rule.valid_from:
        status.reason, status.params = "not_valid_yet", {"valid_from": rule.valid_from.isoformat()}
        return status
    if rule.valid_until and today > rule.valid_until:
        status.reason, status.params = "expired", {"valid_until": rule.valid_until.isoformat()}
        return status
    if item.sex != "any":
        if person.sex not in ("female", "male"):
            status.reason = "sex_missing"
            return status
        if person.sex != item.sex:
            status.reason = "sex_mismatch"
            return status

    needs_birth = item.window is not None or item.age is not None
    if needs_birth and person.birth_date is None:
        status.reason = "birth_date_missing"
        status.last = ordered[0] if ordered else None
        status.entry_count = len(ordered)
        return status
    start, end = age_window(rule, person.birth_date) if person.birth_date else (None, None)
    status.window_start, status.window_end = start, _inclusive(end)

    interval = item.interval
    if isinstance(interval, ChildWindowInterval):
        return _child_window(rule, status, ordered, person.birth_date, today, soon_days)

    counting = [e for e in ordered if (start is None or e.period_end >= start) and (end is None or e.done_on < end)]
    status.entry_count = len(counting)
    last = counting[0] if counting else None
    status.last = last

    if isinstance(interval, OnceInterval):
        return _once(status, last, start, end, today, soon_days)
    if end is not None and today >= end:
        status.state, status.reason = "not_applicable", "window_passed"
        return status
    if isinstance(interval, EveryNYearsInterval):
        return _every_n_years(status, interval, counting, start, end, today, soon_days)
    if isinstance(interval, PerCalendarYearInterval | PerHalfYearInterval):
        return _per_period(status, interval, counting, start, end, today, soon_days)
    if isinstance(interval, CalendarYearGapInterval):
        return _calendar_year_gap(status, interval, last, start, end, today, soon_days)
    raise ValueError(f"unknown interval type for rule {item.id}")  # pragma: no cover - guarded by the catalog model


def _once(
    status: RuleStatus, last: EntryFact | None, start: date | None, end: date | None, today: date, soon_days: int
) -> RuleStatus:
    if last is not None:
        status.state, status.reason = "done_once", "done_in_window"
        return status
    if end is not None and today >= end:
        status.state, status.reason = "not_applicable", "window_passed"
        return status
    status.due_until = _inclusive(end)
    if start is not None and today < start:
        return _classify(
            status, start, today, soon_days, has_last=False, due_reason="never_done", future_reason="age_not_reached"
        )
    status.state, status.reason, status.next_due = "due", "never_done", start
    return status


def _every_n_years(
    status: RuleStatus,
    interval: EveryNYearsInterval,
    counting: list[EntryFact],
    start: date | None,
    end: date | None,
    today: date,
    soon_days: int,
) -> RuleStatus:
    last = counting[0] if counting else None
    if interval.max_count is not None and len(counting) >= interval.max_count:
        status.state, status.reason = "done_once", "max_count_reached"
        status.params = {"max_count": str(interval.max_count)}
        return status
    if last is not None:
        candidate = last.done_on + relativedelta(years=interval.years)
        status.next_due_precision = last.precision
        due_reason, future_reason = "interval_elapsed", "interval_running"
    elif start is not None:
        candidate = start
        due_reason, future_reason = "never_done", "age_not_reached"
    else:
        status.state, status.reason = "due", "never_done"
        return status
    if start is not None and candidate < start:
        candidate, status.next_due_precision = start, "day"
    if end is not None and candidate >= end:
        status.state, status.reason = "ok", "window_ends"
        return status
    status.due_until = _inclusive(end)
    return _classify(
        status,
        candidate,
        today,
        soon_days,
        has_last=last is not None,
        due_reason=due_reason,
        future_reason=future_reason,
    )


def _period_start(day: date, half_year: bool) -> date:
    if half_year and day.month >= 7:
        return date(day.year, 7, 1)
    return date(day.year, 1, 1)


def _per_period(
    status: RuleStatus,
    interval: PerCalendarYearInterval | PerHalfYearInterval,
    counting: list[EntryFact],
    start: date | None,
    end: date | None,
    today: date,
    soon_days: int,
) -> RuleStatus:
    half = isinstance(interval, PerHalfYearInterval)
    if start is not None and today < start:
        status.due_until = None
        return _classify(
            status,
            start,
            today,
            soon_days,
            has_last=False,
            due_reason="due_this_period",
            future_reason="age_not_reached",
        )
    period = _period_start(today, half)
    next_period = period + relativedelta(months=6 if half else 12)
    done = [e for e in counting if _period_start(e.done_on, half) == period]
    if done:
        status.last = done[0]
        status.state, status.reason = "ok", "done_this_period"
        candidate = _later(next_period, start)
        status.next_due = candidate if end is None or (candidate is not None and candidate < end) else None
        status.next_due_precision = "month"
        return status
    status.state, status.reason = "due", "due_this_period"
    status.next_due = _later(period, start)
    status.next_due_precision = "day" if start is not None and start > period else "month"
    period_end = next_period - timedelta(days=1)
    status.due_until = min(period_end, end - timedelta(days=1)) if end is not None else period_end
    return status


def _calendar_year_gap(
    status: RuleStatus,
    interval: CalendarYearGapInterval,
    last: EntryFact | None,
    start: date | None,
    end: date | None,
    today: date,
    soon_days: int,
) -> RuleStatus:
    if last is not None:
        candidate = date(last.done_on.year + interval.calendar_years, 1, 1)
        status.next_due_precision = "month"
        due_reason, future_reason = "interval_elapsed", "interval_running"
    elif start is not None:
        candidate = start
        due_reason, future_reason = "never_done", "age_not_reached"
    else:
        status.state, status.reason = "due", "never_done"
        return status
    if start is not None and candidate < start:
        candidate, status.next_due_precision = start, "day"
    if end is not None and candidate >= end:
        status.state, status.reason = "ok", "window_ends"
        return status
    status.due_until = _inclusive(end)
    return _classify(
        status,
        candidate,
        today,
        soon_days,
        has_last=last is not None,
        due_reason=due_reason,
        future_reason=future_reason,
    )


def _child_window(
    rule: CatalogRule,
    status: RuleStatus,
    ordered: list[EntryFact],
    birth: date | None,
    today: date,
    soon_days: int,
) -> RuleStatus:
    window, tolerance = rule.rule.window, rule.rule.tolerance
    if birth is None or window is None:  # pragma: no cover - checked by the caller / catalog model
        status.reason = "birth_date_missing"
        return status
    w_start, w_end = window.dates(birth)
    t_start, t_end = tolerance.dates(birth) if tolerance else (w_start, w_end)
    early, late = min(w_start, t_start), max(w_end, t_end)
    status.entry_count = len(ordered)
    if ordered:
        status.last = ordered[0]
        status.state, status.reason = "done_once", "done_in_window"
        return status
    status.next_due = w_start
    if tolerance is not None:
        status.params = {
            "tolerance_start": t_start.isoformat(),
            "tolerance_end": (t_end - timedelta(days=1)).isoformat(),
        }
    if today >= late:
        status.state, status.reason = "not_applicable", "window_passed"
        return status
    if today >= w_end:
        status.state, status.reason, status.due_until = "due", "tolerance_open", late - timedelta(days=1)
        return status
    if today >= w_start:
        status.state, status.reason, status.due_until = "due", "window_open", w_end - timedelta(days=1)
        return status
    status.due_until = w_end - timedelta(days=1)
    if today >= early:
        status.state, status.reason = "due_soon", "tolerance_early"
        return status
    if (w_start - today).days <= soon_days:
        status.state, status.reason = "due_soon", "age_not_reached"
    else:
        status.state, status.reason = "not_yet", "age_not_reached"
    return status


def evaluate_all(
    rules: Sequence[CatalogRule],
    person: PersonFacts,
    entries_by_rule: dict[str, list[EntryFact]],
    today: date,
    *,
    soon_days: int = SOON_DAYS,
) -> list[tuple[CatalogRule, RuleStatus]]:
    """All rules, sorted by state (due first) and then catalog order."""
    results = [
        (rule, evaluate(rule, person, entries_by_rule.get(rule.id, []), today, soon_days=soon_days)) for rule in rules
    ]
    order = {state: index for index, state in enumerate(STATES)}
    return sorted(results, key=lambda pair: order[pair[1].state])
