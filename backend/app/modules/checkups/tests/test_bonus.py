"""Zahn-Bonusheft computation (§55 SGB V, 2020 exception, one tolerated gap)."""

from __future__ import annotations

from datetime import date

from app.modules.checkups.bonus import compute_bonus
from app.modules.checkups.catalog import BonusConfig
from app.modules.checkups.tests.helpers import entry

CONFIG = BonusConfig.model_validate(
    {
        "rules": ["dental_adult", "dental_child"],
        "adult_age": 18,
        "levels": [{"years": 0, "percent": 60}, {"years": 5, "percent": 70}, {"years": 10, "percent": 75}],
        "exempt_years": [2020],
        "tolerated_gaps": 1,
        "sources": [{"label": "§55 SGB V", "url": "https://example.org/sgb5-55"}],
    }
)
ADULT = date(1980, 4, 1)
TODAY = date(2026, 6, 1)


def yearly(*years: int):
    return [entry(date(year, 3, 10)) for year in years]


def statuses(result) -> dict[int, str]:
    return {item.year: item.status for item in result.years}


def test_no_entries() -> None:
    result = compute_bonus([], ADULT, TODAY, CONFIG)
    assert result.years == []
    assert (result.streak_years, result.percent) == (0, 60)
    assert result.next_level is not None and result.next_level.percent == 70
    assert result.years_to_next_level == 5


def test_continuous_ten_years_and_open_current_year() -> None:
    result = compute_bonus(yearly(*range(2016, 2026)), ADULT, TODAY, CONFIG)
    assert statuses(result)[2026] == "open"  # current year not done yet -> no gap
    assert (result.streak_years, result.streak_start, result.streak_end) == (10, 2016, 2025)
    assert result.percent == 75 and result.next_level is None and result.tolerated_gap_year is None


def test_current_year_counts_once_done() -> None:
    open_year = compute_bonus(yearly(2021, 2022, 2023, 2024, 2025), ADULT, TODAY, CONFIG)
    assert (open_year.streak_years, open_year.percent) == (5, 70)
    done = compute_bonus(yearly(2021, 2022, 2023, 2024, 2025, 2026), ADULT, TODAY, CONFIG)
    assert (done.streak_years, done.streak_end, statuses(done)[2026]) == (6, 2026, "done")


def test_2020_missing_is_not_a_gap() -> None:
    years = [y for y in range(2015, 2026) if y != 2020]
    result = compute_bonus(yearly(*years), ADULT, TODAY, CONFIG)
    assert statuses(result)[2020] == "exempt"
    assert (result.streak_years, result.streak_start, result.tolerated_gap_year) == (11, 2015, None)
    assert result.percent == 75


def test_one_gap_is_tolerated() -> None:
    years = [y for y in range(2017, 2026) if y != 2022]
    result = compute_bonus(yearly(*years), ADULT, TODAY, CONFIG)
    assert statuses(result)[2022] == "tolerated_gap"
    assert (result.streak_years, result.tolerated_gap_year, result.percent) == (9, 2022, 70)
    assert result.years_to_next_level == 1


def test_two_gaps_restart_the_streak() -> None:
    years = [y for y in range(2014, 2026) if y not in (2018, 2022)]
    result = compute_bonus(yearly(*years), ADULT, TODAY, CONFIG)
    status = statuses(result)
    assert (status[2022], status[2018]) == ("tolerated_gap", "gap")
    assert (result.streak_years, result.streak_start, result.streak_end) == (7, 2019, 2025)
    assert not any(item.in_streak for item in result.years if item.year <= 2018)
    assert result.percent == 70


def test_gap_without_done_year_before_is_not_bridged() -> None:
    result = compute_bonus(yearly(2023), ADULT, TODAY, CONFIG)  # 2024 and 2025 missing
    assert statuses(result) == {2023: "done", 2024: "gap", 2025: "gap", 2026: "open"}
    assert (result.streak_years, result.tolerated_gap_year, result.percent) == (0, None, 60)


def test_minors_need_one_check_up_per_half_year() -> None:
    birth = date(2012, 9, 1)  # adult years from 2030 on
    entries = [entry(date(2023, 2, 1)), entry(date(2023, 9, 1)), entry(date(2024, 3, 1)), entry(date(2025, 1, 5))]
    entries.append(entry(date(2025, 8, 5)))
    result = compute_bonus(entries, birth, TODAY, CONFIG)
    by_year = {item.year: item for item in result.years}
    assert by_year[2023].mode == "half_year" and by_year[2023].status == "done"
    assert (by_year[2024].first_half, by_year[2024].second_half) == (True, False)
    assert by_year[2024].status == "tolerated_gap"
    assert result.streak_years == 3


def test_missing_birth_date_counts_calendar_years() -> None:
    result = compute_bonus(yearly(2024, 2025), None, TODAY, CONFIG)
    assert result.birth_date_missing is True
    assert all(item.mode == "year" for item in result.years)
    assert result.streak_years == 2
