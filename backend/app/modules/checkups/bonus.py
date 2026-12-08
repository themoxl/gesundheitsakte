"""Pure Zahn-Bonusheft computation (§55 SGB V) - no database, ``today`` injected.

Per calendar year from the year of the first dental entry up to the current year:

* adults (from the year of the ``adult_age`` birthday on): at least one check-up in the calendar year;
* before that year: one check-up in each calendar half-year (Jan-Jun and Jul-Dec);
* a missing year listed in ``exempt_years`` (2020) is not a gap and keeps the streak going;
* up to ``tolerated_gaps`` further gaps do not break the streak (BSG B 1 KR 22/25 R) - the most recent gap
  is the tolerated one; a tolerated gap at the very beginning of a streak is not counted;
* the current year is ``open`` until it is over (never a gap) and only counts once it is done.

"Lückenlose Jahre" = length of the streak of calendar years ending at the latest finished (or already
done current) year, bridged years included. The bonus level is the highest level whose ``years`` the
streak reaches. Unverified announcements (``unverified_notes``) are never applied here.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from app.modules.checkups.catalog import BonusConfig, BonusLevel
from app.modules.checkups.engine import EntryFact

YearStatus = Literal["done", "gap", "tolerated_gap", "exempt", "open"]
YearMode = Literal["year", "half_year"]


@dataclass
class BonusYear:
    year: int
    mode: YearMode
    entry_count: int
    first_half: bool | None  # half-year mode only
    second_half: bool | None
    status: YearStatus
    in_streak: bool = False


@dataclass
class BonusResult:
    years: list[BonusYear] = field(default_factory=list)
    streak_years: int = 0
    streak_start: int | None = None
    streak_end: int | None = None
    tolerated_gap_year: int | None = None
    percent: int = 0
    next_level: BonusLevel | None = None
    years_to_next_level: int | None = None
    birth_date_missing: bool = False


def _level_for(levels: Sequence[BonusLevel], streak: int) -> tuple[BonusLevel, BonusLevel | None]:
    current = levels[0]
    upcoming: BonusLevel | None = None
    for level in levels:
        if level.years <= streak:
            current = level
        elif upcoming is None:
            upcoming = level
    return current, upcoming


def compute_bonus(
    entries: Sequence[EntryFact], birth_date: date | None, today: date, config: BonusConfig
) -> BonusResult:
    result = BonusResult(birth_date_missing=birth_date is None)
    entries = [e for e in entries if e.done_on <= today]
    if not entries:
        current, upcoming = _level_for(config.levels, 0)
        result.percent = current.percent
        result.next_level = upcoming
        result.years_to_next_level = upcoming.years if upcoming else None
        return result

    exempt = set(config.exempt_years)
    first_year = min(e.done_on.year for e in entries)
    for year in range(first_year, today.year + 1):
        in_year = [e for e in entries if e.done_on.year == year]
        minor = birth_date is not None and year < birth_date.year + config.adult_age
        if minor:
            first = any(e.done_on.month <= 6 for e in in_year)
            second = any(e.done_on.month >= 7 for e in in_year)
            done = first and second
            mode: YearMode = "half_year"
            halves: tuple[bool | None, bool | None] = (first, second)
        else:
            done = bool(in_year)
            mode = "year"
            halves = (None, None)
        if done:
            status: YearStatus = "done"
        elif year == today.year:
            status = "open"
        elif year in exempt:
            status = "exempt"
        else:
            status = "gap"
        result.years.append(BonusYear(year, mode, len(in_year), halves[0], halves[1], status))

    # streak: walk back from the latest finished year (or the current year once it is done)
    chain: list[BonusYear] = []
    tolerated_left = config.tolerated_gaps
    tolerated: list[BonusYear] = []
    for item in reversed(result.years):
        if item.status == "open":
            continue
        if item.status in ("done", "exempt"):
            chain.append(item)
        elif item.status == "gap" and tolerated_left > 0:
            tolerated_left -= 1
            tolerated.append(item)
            chain.append(item)
        else:
            break
    while chain and chain[-1].status != "done":  # a streak starts with a year that was actually done
        dropped = chain.pop()
        tolerated = [item for item in tolerated if item is not dropped]
    for item in chain:
        item.in_streak = True
    for item in tolerated:
        item.status = "tolerated_gap"
    if chain:
        result.streak_years = len(chain)
        result.streak_end = chain[0].year
        result.streak_start = chain[-1].year
    result.tolerated_gap_year = tolerated[0].year if tolerated else None
    current, upcoming = _level_for(config.levels, result.streak_years)
    result.percent = current.percent
    result.next_level = upcoming
    result.years_to_next_level = upcoming.years - result.streak_years if upcoming else None
    return result
