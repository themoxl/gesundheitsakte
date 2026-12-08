"""Edge cases of the pure parsers (numbers, values, reference ranges, flags, dates)."""

from __future__ import annotations

from datetime import date

import pytest

from app.modules.labs.normalize import (
    format_range,
    parse_date,
    parse_flag,
    parse_number,
    parse_reference,
    parse_value,
    range_flag,
    reference_comparator,
    reference_status,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("5,0", 5.0),
        ("5.0", 5.0),
        ("0,05", 0.05),
        ("1.234,5", 1234.5),
        ("1,234.5", 1234.5),
        ("1.234.567", 1234567.0),
        ("1,234,567", 1234567.0),
        ("1 234", 1234.0),
        ("1 234,5", 1234.5),  # narrow no-break space
        ("-2,5", -2.5),
        ("−2,5", -2.5),  # unicode minus
        ("+3", 3.0),
        ("12,", 12.0),
        ("0.125", 0.125),  # leading zero -> never thousands
        ("1234", 1234.0),
    ],
)
def test_parse_number(text: str, expected: float) -> None:
    result = parse_number(text)
    assert result.value == pytest.approx(expected)


@pytest.mark.parametrize("text", ["", "abc", "5,0,0.1.2", "--5", "1.2.3,4,5", None, "5 mg"])
def test_parse_number_rejects(text: str | None) -> None:
    assert parse_number(text).value is None


def test_parse_number_ambiguous_thousands() -> None:
    assert parse_number("12.500").ambiguous is True
    assert parse_number("12.500").value == pytest.approx(12.5)
    # plausibility decides: leukocytes per µl -> thousands
    in_range = parse_number("12.500", plausible=lambda v: 1000 <= v <= 100000)
    assert in_range.value == pytest.approx(12500) and not in_range.ambiguous
    # urine specific gravity -> decimal
    sg = parse_number("1.020", plausible=lambda v: 0.99 <= v <= 1.08)
    assert sg.value == pytest.approx(1.02) and not sg.ambiguous
    # both plausible -> decimal but flagged
    both = parse_number("1.500", plausible=lambda v: True)
    assert both.value == pytest.approx(1.5) and both.ambiguous


@pytest.mark.parametrize(
    ("text", "num", "comparator", "flag"),
    [
        ("<0,5", 0.5, "<", None),
        ("< 0,5", 0.5, "<", None),
        ("<=10", 10.0, "<=", None),
        ("≤ 10", 10.0, "<=", None),
        ("≥ 90", 90.0, ">=", None),
        (">90", 90.0, ">", None),
        ("> 90", 90.0, ">", None),
        ("kleiner 5", 5.0, "<", None),
        ("über 60", 60.0, ">", None),
        ("5,8 H", 5.8, None, "H"),
        ("5,8H", 5.8, None, "H"),
        ("3,1 L", 3.1, None, "L"),
        ("142 +", 142.0, None, "H"),
        ("12,0 -", 12.0, None, "L"),
        ("12,5 (H)", 12.5, None, "H"),
        ("*12,5", 12.5, None, "*"),
        ("↑ 7,1", 7.1, None, "H"),
        ("< 0,5 H", 0.5, "<", "H"),
        ("-3", -3.0, None, None),
    ],
)
def test_parse_value_numeric(text: str, num: float, comparator: str | None, flag: str | None) -> None:
    parsed = parse_value(text)
    assert parsed.ok and parsed.value_num == pytest.approx(num)
    assert parsed.comparator == comparator
    assert parsed.flag == flag


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("negativ", "negativ"),
        ("Negativ", "negativ"),
        ("neg.", "negativ"),
        ("-", "negativ"),
        ("positiv", "positiv"),
        ("pos.", "positiv"),
        ("+", "+"),
        ("++", "++"),
        ("+++", "+++"),
        ("(+)", "(+)"),
        ("Spur", "Spur"),
        ("Spuren", "Spur"),
        ("n.n.", "nicht nachweisbar"),
        ("nicht nachweisbar", "nicht nachweisbar"),
        ("normal", "normal"),
    ],
)
def test_parse_value_qualitative(text: str, expected: str) -> None:
    parsed = parse_value(text)
    assert parsed.ok and parsed.qualitative and parsed.value_num is None
    assert parsed.value_text == expected


@pytest.mark.parametrize("text", ["folgt", "s.u.", "storniert", "entfällt", "n.b.", "---", "hämolytisch"])
def test_parse_value_placeholders_are_no_result(text: str) -> None:
    parsed = parse_value(text)
    assert not parsed.ok and parsed.no_result


def test_parse_value_free_text_and_empty() -> None:
    assert parse_value("").ok is False
    assert parse_value(None).ok is False
    parsed = parse_value("klar")
    assert parsed.ok and parsed.value_text == "klar" and not parsed.qualitative


@pytest.mark.parametrize(
    ("text", "low", "high"),
    [
        ("3,5 - 5,0", 3.5, 5.0),
        ("3,5-5,0", 3.5, 5.0),
        ("3,5–5,0", 3.5, 5.0),
        ("3,5 bis 5,0", 3.5, 5.0),
        ("2.9-4.9", 2.9, 4.9),
        ("0 - 10", 0.0, 10.0),
        ("-2 - 2", -2.0, 2.0),
        ("3,5 - 5,0 mmol/l", 3.5, 5.0),
        ("Norm: 135-145", 135.0, 145.0),
        ("(4,0 - 5,6)", 4.0, 5.6),
        ("< 200", None, 200.0),
        ("<200", None, 200.0),
        ("≤ 5,6 %", None, 5.6),
        ("bis 129", None, 129.0),
        ("bis 5", None, 5.0),
        ("kleiner 0,5", None, 0.5),
        ("> 40", 40.0, None),
        (">= 60", 60.0, None),
        ("über 40", 40.0, None),
        ("ab 1,0", 1.0, None),
    ],
)
def test_parse_reference(text: str, low: float | None, high: float | None) -> None:
    ref = parse_reference(text)
    assert ref is not None and ref.ok
    assert ref.low == (pytest.approx(low) if low is not None else None)
    assert ref.high == (pytest.approx(high) if high is not None else None)
    assert ref.text


@pytest.mark.parametrize("text", ["negativ", "neg.", "nicht nachweisbar", "normal"])
def test_parse_reference_qualitative(text: str) -> None:
    ref = parse_reference(text)
    assert ref is not None and ref.ok and ref.qualitative and ref.low is None and ref.high is None


@pytest.mark.parametrize("text", ["m: 13,5-17,5 w: 12,0-16,0", "5,0 - 3,5", "siehe Kommentar", "13,5-17,5 / 12-16"])
def test_parse_reference_unparseable_keeps_text(text: str) -> None:
    ref = parse_reference(text)
    assert ref is not None and not ref.ok and ref.text


@pytest.mark.parametrize("text", [None, "", "-", "  "])
def test_parse_reference_absent(text: str | None) -> None:
    assert parse_reference(text) is None


@pytest.mark.parametrize(
    ("text", "flag"),
    [
        ("H", "H"),
        ("h", "H"),
        ("+", "H"),
        ("↑", "H"),
        ("hoch", "H"),
        ("L", "L"),
        ("-", "L"),
        ("↓", "L"),
        ("HH", "HH"),
        ("++", "HH"),
        ("LL", "LL"),
        ("*", "*"),
        ("!", "*"),
        ("(H)", "H"),
        ("", None),
        (None, None),
        ("xyz", "xyz"),
    ],
)
def test_parse_flag(text: str | None, flag: str | None) -> None:
    assert parse_flag(text) == flag


def test_range_flag() -> None:
    assert range_flag(5.0, None, 3.5, 5.0) is None  # bounds inclusive
    assert range_flag(5.1, None, 3.5, 5.0) == "H"
    assert range_flag(3.4, None, 3.5, 5.0) == "L"
    assert range_flag(250, None, None, 200) == "H"
    assert range_flag(30, None, 40, None) == "L"
    assert range_flag(None, None, None, None) is None
    # comparators: "<0,5" with lower limit 1 is certainly below; with range 0-5 unknown
    assert range_flag(0.5, "<", 1.0, 5.0) == "L"
    assert range_flag(0.5, "<", 0.0, 5.0) is None
    assert range_flag(90, ">", None, 60) == "H"
    assert range_flag(90, ">", 60, None) is None
    # qualitative
    assert range_flag(None, None, None, None, value_text="++", ref_text="negativ") == "!"
    assert range_flag(None, None, None, None, value_text="negativ", ref_text="negativ") is None


@pytest.mark.parametrize(
    ("reference", "result", "position", "bound"),
    [
        ("< 5", "5", "above", "<"),
        ("bis 5", "5", "within", "<="),
        ("≤ 5", "<=5", "within", "<="),
        ("< 5", "<=5", "unknown", "<"),
        ("< 5", "<5", "within", "<"),
        ("ab 5", "5", "within", ">="),
        ("über 5", "5", "below", ">"),
        ("Ref: > 5", ">5", "within", ">"),
        ("> 5", ">=5", "unknown", ">"),
        ("3–5", "<=3", "unknown", None),
        ("3–5", "<3", "below", None),
        ("3–5", ">=5", "unknown", None),
        ("3–5", ">5", "above", None),
        ("3–5", "<4", "unknown", None),
        ("3–5", "3", "within", None),
        ("negativ", "neg.", "within", None),
        ("negativ", "++", "different", None),
        ("siehe Kommentar", "4", "unknown", None),
        (None, "5", "no_reference", None),
    ],
)
def test_reference_status(reference: str | None, result: str, position: str, bound: str | None) -> None:
    ref = parse_reference(reference)
    low, high, text = (ref.low, ref.high, ref.text) if ref else (None, None, None)
    value = parse_value(result)
    assert reference_comparator(low, high, text) == bound
    assert (
        reference_status(value.value_num, value.comparator, low, high, value_text=value.value_text, ref_text=text)
        == position
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("12.03.2026", date(2026, 3, 12)),
        ("2.3.2026", date(2026, 3, 2)),
        ("12.03.26", date(2026, 3, 12)),
        ("12.03.98", date(1998, 3, 12)),
        ("2026-03-12", date(2026, 3, 12)),
        ("12/03/2026", date(2026, 3, 12)),
        ("Wert_12.03.2026", date(2026, 3, 12)),
        ("Wert 12.03.2026 08:15", date(2026, 3, 12)),
        ("31.02.2026", None),
        ("", None),
        ("kein Datum", None),
    ],
)
def test_parse_date(text: str, expected: date | None) -> None:
    assert parse_date(text, today=date(2026, 12, 3)) == expected


def test_format_range() -> None:
    fmt = str
    assert format_range(3.5, 5.0, fmt) == "3.5–5.0"
    assert format_range(None, 200, fmt) == "< 200"
    assert format_range(40, None, fmt) == "> 40"
    assert format_range(None, None, fmt) is None
