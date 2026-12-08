"""Pure parsing helpers for lab values (no database access, fully unit tested).

=====================================================  =========================================================
``parse_number("1.234,5")``                             German/English decimal and thousands separators
``parse_value("<0,5")`` / ``parse_value("++")``        number + comparator, qualitative text, attached flags
``parse_reference("3,5 - 5,0")``                        reference range as printed (``< 200``, ``bis 5``, ``> 40``)
``parse_flag("+")``                                     printed flag -> ``H`` / ``L`` / ``HH`` / ``LL`` / ``*``
``parse_date("12.03.26")``                              dates in German/ISO notation (also inside column headers)
``range_flag(value, comparator, low, high)``            ``H`` / ``L`` / ``!`` relative to the *printed* range
=====================================================  =========================================================

Nothing here invents values: unparseable input is reported (``ok=False``), never guessed. Raw strings are
kept by the caller in the ``raw_*`` columns.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Literal

Plausible = Callable[[float], bool | None]

_SPACE_CHARS = "     '’"  # nbsp, narrow nbsp, thin space, figure space, space, apostrophes
_NUMBER_RE = re.compile(r"^[+-]?\d[\d.,]*$")


@dataclass(frozen=True)
class NumberResult:
    value: float | None
    ambiguous: bool = False  # "1.234" could be 1,234 (decimal point) or 1234 (German thousands)


def _clean(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    return text.replace("−", "-").strip()  # unicode minus -> ASCII minus


def parse_number(text: str | None, plausible: Plausible | None = None) -> NumberResult:
    """Parse a number written in German or English notation.

    * both ``.`` and ``,`` present: the right-most one is the decimal separator (``1.234,5`` / ``1,234.5``)
    * only ``,``: one comma = decimal comma (``5,0``), several = thousands (``1,234,567``)
    * only ``.``: several = thousands; one followed by exactly three digits (``12.500``) is ambiguous - the
      ``plausible`` callback (value -> in plausible range?) decides, otherwise decimal point + ``ambiguous``.
    """
    if text is None:
        return NumberResult(None)
    raw = _clean(text)
    for char in _SPACE_CHARS:
        raw = raw.replace(char, "")
    if not raw or not _NUMBER_RE.match(raw):
        return NumberResult(None)
    sign = -1.0 if raw.startswith("-") else 1.0
    body = raw.lstrip("+-")
    if body.endswith((".", ",")):
        body = body[:-1]
    dots, commas = body.count("."), body.count(",")
    ambiguous = False
    try:
        if dots and commas:
            decimal_sep = "." if body.rfind(".") > body.rfind(",") else ","
            thousands_sep = "," if decimal_sep == "." else "."
            if body.count(decimal_sep) > 1:
                return NumberResult(None)
            value = float(body.replace(thousands_sep, "").replace(decimal_sep, "."))
        elif commas:
            value = float(body.replace(",", "")) if commas > 1 else float(body.replace(",", "."))
        elif dots > 1:
            value = float(body.replace(".", ""))
        elif dots == 1:
            integer, fraction = body.split(".")
            as_decimal = float(body)
            if len(fraction) == 3 and integer and integer != "0" and len(integer) <= 3:
                as_thousands = float(integer + fraction)
                verdict_decimal = plausible(sign * as_decimal) if plausible else None
                verdict_thousands = plausible(sign * as_thousands) if plausible else None
                if verdict_thousands and not verdict_decimal:
                    value = as_thousands
                elif verdict_decimal and not verdict_thousands:
                    value = as_decimal
                else:
                    value, ambiguous = as_decimal, True
            else:
                value = as_decimal
        else:
            value = float(body)
    except ValueError:
        return NumberResult(None)
    return NumberResult(sign * value, ambiguous)


# --- flags ---------------------------------------------------------------------------------------
_FLAG_MAP = {
    "h": "H",
    "+": "H",
    "↑": "H",
    "hoch": "H",
    "high": "H",
    "erhöht": "H",
    "erhoeht": "H",
    "hh": "HH",
    "++": "HH",
    "↑↑": "HH",
    "l": "L",
    "-": "L",
    "↓": "L",
    "niedrig": "L",
    "low": "L",
    "erniedrigt": "L",
    "ll": "LL",
    "--": "LL",
    "↓↓": "LL",
    "*": "*",
    "!": "*",
    "a": "*",
    "auffällig": "*",
    "pathologisch": "*",
    "path": "*",
}


def parse_flag(text: str | None) -> str | None:
    """Normalise a printed flag: ``H``/``L`` (also ``+``/``-``/arrows), ``HH``/``LL``, ``*`` (unspecified)."""
    if text is None:
        return None
    key = _clean(text).strip("() []").casefold()
    if not key:
        return None
    if key in _FLAG_MAP:
        return _FLAG_MAP[key]
    return _clean(text)[:8]  # unknown marker: keep as printed (short)


# --- values --------------------------------------------------------------------------------------
_COMPARATORS: list[tuple[str, str]] = [
    ("<=", "<="),
    (">=", ">="),
    ("≤", "<="),
    ("≥", ">="),
    ("<", "<"),
    (">", ">"),
    ("kleiner als", "<"),
    ("kleiner", "<"),
    ("unter", "<"),
    ("größer als", ">"),
    ("groesser als", ">"),
    ("größer", ">"),
    ("groesser", ">"),
    ("über", ">"),
    ("ueber", ">"),
]

# qualitative results -> normalised German token
_QUALITATIVE = {
    "negativ": "negativ",
    "neg": "negativ",
    "negative": "negativ",
    "-": "negativ",
    "positiv": "positiv",
    "pos": "positiv",
    "positive": "positiv",
    "schwach positiv": "schwach positiv",
    "+": "+",
    "++": "++",
    "+++": "+++",
    "++++": "++++",
    "(+)": "(+)",
    "+/-": "(+)",
    "spur": "Spur",
    "spuren": "Spur",
    "sp": "Spur",
    "nicht nachweisbar": "nicht nachweisbar",
    "nicht nachw": "nicht nachweisbar",
    "n.n": "nicht nachweisbar",
    "n. n": "nicht nachweisbar",
    "nn": "nicht nachweisbar",
    "kein": "nicht nachweisbar",
    "keine": "nicht nachweisbar",
    "nachweisbar": "nachweisbar",
    "normal": "normal",
    "norm": "normal",
    "unauffällig": "unauffällig",
    "unauffaellig": "unauffällig",
    "vereinzelt": "vereinzelt",
    "reichlich": "reichlich",
}
QUALITATIVE_NEGATIVE = frozenset({"negativ", "nicht nachweisbar", "normal", "unauffällig"})
QUALITATIVE_POSITIVE = frozenset(
    {"positiv", "schwach positiv", "+", "++", "+++", "++++", "(+)", "Spur", "nachweisbar", "vereinzelt", "reichlich"}
)

# printed placeholders that are not a result ("Ergebnis folgt", cancelled, haemolytic ...)
_NO_RESULT = re.compile(
    r"^(folgt|s\.?\s*u\.?|siehe.*|s\.\s*befund.*|storniert|entfällt|entfaellt|nicht bestimmt|n\.?\s*b\.?|"
    r"abgebrochen|hämolytisch|haemolytisch|nicht auswertbar|kein material|material fehlt|-{2,}|x|\?+|/|—|–)$",
    re.IGNORECASE,
)
_TRAILING_FLAG = re.compile(r"^(?P<value>.*?\d)\s*(?P<flag>\(?(?:HH|LL|H|L|h|l|\+\+|--|\+|-|\*|!|↑↑|↓↓|↑|↓)\)?)$")
_LEADING_FLAG = re.compile(r"^(?P<flag>\*|!|↑↑|↓↓|↑|↓)\s*(?P<value>.+)$")


@dataclass(frozen=True)
class ParsedValue:
    ok: bool
    value_num: float | None = None
    comparator: str | None = None
    value_text: str | None = None
    flag: str | None = None  # flag attached to the value ("5,8 H", "*12")
    ambiguous: bool = False
    no_result: bool = False  # "folgt", "storniert" ... - a placeholder, not a value
    qualitative: bool = False


def _split_comparator(text: str) -> tuple[str | None, str]:
    lowered = text.casefold()
    for token, comparator in _COMPARATORS:
        if lowered.startswith(token):
            return comparator, text[len(token) :].strip(" =")
    return None, text


def parse_value(text: str | None, plausible: Plausible | None = None) -> ParsedValue:
    """``"5,8"`` -> 5.8 · ``"<0,5"`` -> (<, 0.5) · ``"negativ"``/``"++"`` -> text · ``"5,8 H"`` -> 5.8 + flag H."""
    if text is None:
        return ParsedValue(ok=False)
    raw = _clean(text)
    raw = re.sub(r"\s+", " ", raw)
    if not raw:
        return ParsedValue(ok=False)
    if _NO_RESULT.match(raw):
        return ParsedValue(ok=False, no_result=True)
    key = raw.casefold().rstrip(".")
    if key in _QUALITATIVE:
        return ParsedValue(ok=True, value_text=_QUALITATIVE[key], qualitative=True)
    flag: str | None = None
    body = raw
    match = _LEADING_FLAG.match(body)
    if match and parse_number(_split_comparator(match.group("value"))[1]).value is not None:
        flag, body = parse_flag(match.group("flag")), match.group("value").strip()
    comparator, number_text = _split_comparator(body)
    number = parse_number(number_text, plausible)
    if number.value is None:
        match = _TRAILING_FLAG.match(number_text)
        if match:
            candidate = parse_number(match.group("value"), plausible)
            if candidate.value is not None:
                number = candidate
                flag = flag or parse_flag(match.group("flag"))
    if number.value is not None:
        return ParsedValue(
            ok=True, value_num=number.value, comparator=comparator, flag=flag, ambiguous=number.ambiguous
        )
    # free text result (e.g. "klar", "gelb", "10-20 /GF"): keep as text, the caller warns
    return ParsedValue(ok=True, value_text=raw[:200])


# --- reference ranges ----------------------------------------------------------------------------
_NUM = r"[+-]?\d[\d.,]*"
_RANGE_RE = re.compile(
    rf"^(?P<low>{_NUM})\s*(?:-|–|—|bis|to|\.\.\.?|…)\s*(?P<high>{_NUM})\s*(?P<rest>.*)$", re.IGNORECASE
)
_UPPER_RE = re.compile(
    rf"^(?:<\s*=|≤|(?P<strict><|kleiner\s+als|kleiner|unter)|bis|max\.?|maximal|höchstens|hoechstens)\s*(?P<num>{_NUM})"
    r"\s*(?P<rest>.*)$",
    re.IGNORECASE,
)
_LOWER_RE = re.compile(
    rf"^(?:>\s*=|≥|(?P<strict>>|größer\s+als|groesser\s+als|größer|groesser|über|ueber)|ab|min\.?|mindestens)\s*"
    rf"(?P<num>{_NUM})\s*(?P<rest>.*)$",
    re.IGNORECASE,
)
_REF_PREFIX = re.compile(r"^(?:ref(?:erenz(?:bereich)?)?|norm(?:al)?(?:bereich|wert)?|nb)\s*[:.]?\s*", re.IGNORECASE)


@dataclass(frozen=True)
class RefRange:
    ok: bool  # parsed (numeric range, half range or qualitative reference)
    low: float | None = None
    high: float | None = None
    text: str | None = None  # printed text, whitespace collapsed
    qualitative: bool = False


def _rest_ok(rest: str) -> bool:
    """Text after the numbers may be a unit or a bracket, but no further numbers (sex-specific ranges ...)."""
    return not re.search(r"\d", rest.strip(" ()[]"))


def parse_reference(text: str | None) -> RefRange | None:
    """``"3,5 - 5,0"`` · ``"< 200"`` · ``"> 40"`` · ``"bis 5"`` · ``"negativ"``. ``None`` = no reference printed."""
    if text is None:
        return None
    cleaned = re.sub(r"\s+", " ", _clean(text)).strip()
    if cleaned in ("", "-", "—", "–", "/", "--"):
        return None
    qualitative = _QUALITATIVE.get(cleaned.casefold().strip(" ()[]").rstrip("."))
    body = cleaned if qualitative else _REF_PREFIX.sub("", cleaned).strip(" ()[]")
    qualitative = qualitative or _QUALITATIVE.get(body.casefold().rstrip("."))
    if qualitative is not None:
        return RefRange(ok=True, text=qualitative, qualitative=True)
    match = _RANGE_RE.match(body)
    if match and _rest_ok(match.group("rest")):
        low, high = parse_number(match.group("low")).value, parse_number(match.group("high")).value
        if low is not None and high is not None and low <= high:
            return RefRange(ok=True, low=low, high=high, text=body)
    match = _UPPER_RE.match(body)
    if match and _rest_ok(match.group("rest")):
        high = parse_number(match.group("num")).value
        if high is not None:
            return RefRange(ok=True, high=high, text=body)
    match = _LOWER_RE.match(body)
    if match and _rest_ok(match.group("rest")):
        low = parse_number(match.group("num")).value
        if low is not None:
            return RefRange(ok=True, low=low, text=body)
    return RefRange(ok=False, text=cleaned[:120])


ReferenceStatus = Literal["within", "above", "below", "different", "unknown", "no_reference"]
ReferenceComparator = Literal["<", "<=", ">", ">="]
OutFlag = Literal["H", "L", "!"]


def reference_comparator(low: float | None, high: float | None, ref_text: str | None) -> ReferenceComparator | None:
    """Keep the original open/closed end of a one-sided interval, also for existing observations."""
    text = _REF_PREFIX.sub("", _clean(ref_text or "")).strip(" ()[]")
    if high is not None and low is None:
        match = _UPPER_RE.match(text)
        return "<" if match and match["strict"] else "<="
    if low is not None and high is None:
        match = _LOWER_RE.match(text)
        return ">" if match and match["strict"] else ">="
    return None


def reference_status(
    value_num: float | None,
    comparator: str | None,
    low: float | None,
    high: float | None,
    *,
    value_text: str | None = None,
    ref_text: str | None = None,
) -> ReferenceStatus:
    """Compare only when the entire set of possible results has a definite position in the printed range."""
    if low is None and high is None:
        if not ref_text:
            return "no_reference"
        result = _QUALITATIVE.get((value_text or "").strip().casefold())
        expected = _QUALITATIVE.get(ref_text.strip().casefold())
        if expected and result == expected:
            return "within"
        if expected in QUALITATIVE_NEGATIVE and result in QUALITATIVE_POSITIVE:
            return "different"
        return "unknown"
    if value_num is None or (low is not None and high is not None and low > high):
        return "unknown"

    bound = reference_comparator(low, high, ref_text)
    below = low is not None and (value_num < low or (value_num == low and bound == ">"))
    above = high is not None and (value_num > high or (value_num == high and bound == "<"))
    if comparator in ("<", "<="):
        if below or (value_num == low and comparator == "<"):
            return "below"
        if low is None and (not above or (value_num == high and comparator == "<")):
            return "within"
        return "unknown"
    if comparator in (">", ">="):
        if above or (value_num == high and comparator == ">"):
            return "above"
        if high is None and (not below or (value_num == low and comparator == ">")):
            return "within"
        return "unknown"
    if comparator:
        return "unknown"
    if below:
        return "below"
    return "above" if above else "within"


OUT_FLAGS: dict[ReferenceStatus, OutFlag] = {"above": "H", "below": "L", "different": "!"}


def range_flag(
    value_num: float | None,
    comparator: str | None,
    low: float | None,
    high: float | None,
    *,
    value_text: str | None = None,
    ref_text: str | None = None,
) -> OutFlag | None:
    return OUT_FLAGS.get(reference_status(value_num, comparator, low, high, value_text=value_text, ref_text=ref_text))


# --- dates ---------------------------------------------------------------------------------------
_DATE_DE = re.compile(r"(?<!\d)(\d{1,2})\.(\d{1,2})\.(\d{4}|\d{2})(?!\d)")
_DATE_ISO = re.compile(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)")
_DATE_SLASH = re.compile(r"(?<!\d)(\d{1,2})/(\d{1,2})/(\d{4})(?!\d)")


def _year(text: str, today: date | None) -> int:
    year = int(text)
    if len(text) == 2:
        pivot = ((today or date.today()).year + 1) % 100
        year += 2000 if year <= pivot else 1900
    return year


def parse_date(text: str | None, today: date | None = None) -> date | None:
    """First date found in ``text``: ``12.03.2026``, ``12.3.26``, ``2026-03-12``, ``12/03/2026`` (day first)."""
    if not text:
        return None
    for pattern, order in ((_DATE_ISO, "ymd"), (_DATE_DE, "dmy"), (_DATE_SLASH, "dmy")):
        match = pattern.search(text)
        if not match:
            continue
        a, b, c = match.groups()
        try:
            if order == "ymd":
                return date(int(a), int(b), int(c))
            return date(_year(c, today), int(b), int(a))
        except ValueError:
            continue
    return None


def format_range(low: float | None, high: float | None, fmt: Callable[[float], str]) -> str | None:
    """``3,5–5,0`` · ``< 200`` · ``> 40`` (numbers formatted by ``fmt``)."""
    if low is not None and high is not None:
        return f"{fmt(low)}–{fmt(high)}"
    if high is not None:
        return f"< {fmt(high)}"
    if low is not None:
        return f"> {fmt(low)}"
    return None
