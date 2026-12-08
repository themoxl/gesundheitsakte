"""Rule engine for the Impfbuch: status per target disease from catalog rules (pure functions, no DB).

Only catalog rules are applied (thea.md §7: no recommendations beyond the catalog). See
catalog/immunizations/README.md for the semantics.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Literal

from dateutil.relativedelta import relativedelta

from app.modules.immunizations.catalog import ImmunizationCatalog, Rule

RuleStatusKind = Literal["current", "due_soon", "due", "no_entry", "complete", "open", "not_recorded"]
UNASSIGNED = "_unassigned"

# Higher = more relevant when several targets of one rule disagree
_RANK: dict[str, int] = {
    "due": 6,
    "open": 5,
    "due_soon": 4,
    "no_entry": 3,
    "not_recorded": 2,
    "current": 1,
    "complete": 0,
}


@dataclass(frozen=True)
class Dose:
    id: str
    administered_on: date
    vaccine_name: str
    targets: tuple[str, ...]
    dose_number: int | None = None


@dataclass
class RuleEvaluation:
    rule: Rule
    target_id: str
    status: RuleStatusKind
    due_on: date | None = None  # booster: last dose + interval; window: start of the age window
    window_end: date | None = None
    last_dose: Dose | None = None
    doses_counted: int = 0


@dataclass
class TargetStatus:
    target_id: str
    doses: list[Dose] = field(default_factory=list)
    evaluations: list[RuleEvaluation] = field(default_factory=list)

    @property
    def last_dose(self) -> Dose | None:
        return self.doses[-1] if self.doses else None


@dataclass
class RuleSummary:
    """One rule over all its targets (used for reminders and Thea, so Td appears once, not per disease)."""

    rule: Rule
    status: RuleStatusKind
    due_on: date | None
    last_dose: Dose | None
    doses_counted: int
    evaluations: list[RuleEvaluation]


def age_on(birth: date, day: date) -> int:
    years = day.year - birth.year
    if (day.month, day.day) < (birth.month, birth.day):
        years -= 1
    return years


def add_interval(day: date, years: int = 0, months: int = 0) -> date:
    return day + relativedelta(years=years, months=months)


def _in_range(age: int, rule: Rule) -> bool:
    return (rule.age_min is None or age >= rule.age_min) and (rule.age_max is None or age <= rule.age_max)


def _evaluate_booster(
    rule: Rule, target_id: str, doses: Sequence[Dose], birth: date, today: date, due_soon_days: int
) -> RuleEvaluation | None:
    last = doses[-1] if doses else None
    due = add_interval(last.administered_on, rule.interval_years, rule.interval_months) if last else None
    applicable = _in_range(age_on(birth, today), rule) or (due is not None and _in_range(age_on(birth, due), rule))
    if not applicable:
        return None
    if last is None or due is None:
        return RuleEvaluation(rule, target_id, "no_entry")
    if due <= today:
        status: RuleStatusKind = "due"
    elif (due - today).days <= due_soon_days:
        status = "due_soon"
    else:
        status = "current"
    return RuleEvaluation(rule, target_id, status, due_on=due, last_dose=last, doses_counted=len(doses))


def _evaluate_window(
    rule: Rule, target_id: str, doses: Sequence[Dose], birth: date, today: date
) -> RuleEvaluation | None:
    assert rule.age_min is not None and rule.doses is not None
    start = add_interval(birth, rule.age_min)
    if today < start:
        return None  # window has not begun - not shown yet
    end = add_interval(birth, rule.age_max + 1) - timedelta(days=1) if rule.age_max is not None else None
    counted = [d for d in doses if d.administered_on >= start and (end is None or d.administered_on <= end)]
    if len(counted) >= rule.doses:
        status: RuleStatusKind = "complete"
    elif end is None or today <= end:
        status = "open"
    else:
        status = "not_recorded"
    return RuleEvaluation(
        rule,
        target_id,
        status,
        due_on=start,
        window_end=end,
        last_dose=counted[-1] if counted else None,
        doses_counted=len(counted),
    )


def evaluate(
    catalog: ImmunizationCatalog, birth_date: date | None, doses: Iterable[Dose], today: date
) -> list[TargetStatus]:
    """Status per target disease. Targets appear when they have doses or an applicable rule; doses without
    any target are grouped under ``UNASSIGNED``. Without a birth date no rule is evaluated."""
    by_target: dict[str, list[Dose]] = {}
    for dose in sorted(doses, key=lambda d: (d.administered_on, d.id)):
        for target_id in dose.targets or (UNASSIGNED,):
            by_target.setdefault(target_id, []).append(dose)
    active_rules = [r for r in catalog.rules.values() if r.active_on(today)]
    order = [*catalog.targets, *sorted(t for t in by_target if t not in catalog.targets and t != UNASSIGNED)]
    out: list[TargetStatus] = []
    for target_id in order:
        target_doses = by_target.get(target_id, [])
        evaluations: list[RuleEvaluation] = []
        if birth_date is not None:
            for rule in active_rules:
                if target_id not in rule.targets:
                    continue
                if rule.kind == "booster":
                    result = _evaluate_booster(rule, target_id, target_doses, birth_date, today, catalog.due_soon_days)
                else:
                    result = _evaluate_window(rule, target_id, target_doses, birth_date, today)
                if result is not None:
                    evaluations.append(result)
        if target_doses or evaluations:
            out.append(TargetStatus(target_id, target_doses, evaluations))
    if UNASSIGNED in by_target:
        out.append(TargetStatus(UNASSIGNED, by_target[UNASSIGNED], []))
    return out


def summarize_rules(statuses: Iterable[TargetStatus]) -> list[RuleSummary]:
    grouped: dict[str, list[RuleEvaluation]] = {}
    for status in statuses:
        for evaluation in status.evaluations:
            grouped.setdefault(evaluation.rule.id, []).append(evaluation)
    out: list[RuleSummary] = []
    for evaluations in grouped.values():
        rule = evaluations[0].rule
        if rule.kind == "booster":
            with_due = [e for e in evaluations if e.due_on is not None]
            pick = min(with_due, key=lambda e: e.due_on or date.max) if with_due else evaluations[0]
            counted = pick.doses_counted
        else:
            pick = max(evaluations, key=lambda e: (_RANK[e.status], -e.doses_counted))
            counted = min(e.doses_counted for e in evaluations)
        out.append(RuleSummary(rule, pick.status, pick.due_on, pick.last_dose, counted, evaluations))
    out.sort(key=lambda s: (-_RANK[s.status], s.due_on or date.max, s.rule.id))
    return out
