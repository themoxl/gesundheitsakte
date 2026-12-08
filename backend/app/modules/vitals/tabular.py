"""XLSX/XLS/CSV import with column mapping (plan.md §9 "Datei-Importe").

Pipeline: :func:`read_workbook` -> :func:`detect` (header row, column fields, layout) -> :func:`normalize`
(one :class:`ImportRow` per measurement, validated against the catalog typo guards and deduplicated) ->
the API writes the ``new`` rows with :func:`app.modules.vitals.service.record_measurement`.

Two blood-pressure layouts are recognised automatically:

* ``device`` (Format A, device export, one row per measurement):
  ``Datum | Uhrzeit | Systolisch (mmHg) | Diastolisch (mmHg) | Puls (1/min) | Notiz``
* ``diary`` (Format B, one row per day with time-of-day slots):
  ``Datum | Morgens Sys | Morgens Dia | Morgens Puls | Abends Sys | Abends Dia | Abends Puls``
  (slot times configurable, default morning 08:00, evening 20:00 local time)

Everything else is ``generic``: German/English header synonyms, German date formats, Excel serial dates.
"""

from __future__ import annotations

import csv
import io
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Literal

from pydantic import Field, field_validator
from sqlalchemy.orm import Session

from app.core.observations.models import ObservationCode
from app.modules.vitals.service import MeasurementError, find_same_measurement, prepare_value, zone
from app.modules.vitals.types import VITAL_TYPES
from app.schemas import ApiModel

MAX_ROWS = 100_000
HEADER_SCAN_ROWS = 15
TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")

ImportField = Literal[
    "date",
    "time",
    "datetime",
    "systolic",
    "diastolic",
    "pulse",
    "resting_pulse",
    "weight",
    "temperature",
    "spo2",
    "respiratory_rate",
    "height",
    "bmi",
    "note",
    "device",
]
VALUE_FIELDS: dict[str, tuple[str, str]] = {  # field -> (vital type slug, component key)
    "systolic": ("bp", "systolic"),
    "diastolic": ("bp", "diastolic"),
    "pulse": ("pulse", "value"),  # becomes the BP pulse when systolic/diastolic share the slot
    "resting_pulse": ("resting_pulse", "value"),
    "weight": ("weight", "value"),
    "temperature": ("temperature", "value"),
    "spo2": ("spo2", "value"),
    "respiratory_rate": ("respiratory_rate", "value"),
    "height": ("height", "value"),
    "bmi": ("bmi", "value"),
}
SLOT_DEFAULTS: dict[str, str] = {"morning": "08:00", "noon": "12:00", "evening": "20:00", "night": "22:00"}
SLOT_WORDS: dict[str, tuple[str, ...]] = {
    "morning": ("morgens", "morgen", "frueh", "vormittags", "vormittag", "morning", "mo"),
    "noon": ("mittags", "mittag", "nachmittags", "nachmittag", "noon", "midday", "afternoon"),
    "evening": ("abends", "abend", "evening", "ab"),
    "night": ("nachts", "nacht", "night", "spaet"),
}
SYNONYMS: dict[str, tuple[str, ...]] = {
    "datetime": (
        "zeitpunkt",
        "datum uhrzeit",
        "datum und uhrzeit",
        "datum zeit",
        "messzeitpunkt",
        "gemessen am",
        "date time",
        "datetime",
        "timestamp",
        "zeitstempel",
    ),
    "date": ("datum", "date", "tag", "day", "messdatum", "datum der messung", "measurement date"),
    "time": ("uhrzeit", "zeit", "time", "uhr", "messzeit", "measurement time"),
    "systolic": (
        "systolisch",
        "systole",
        "sys",
        "syst",
        "systolic",
        "sbp",
        "oberer wert",
        "rr sys",
        "systolischer blutdruck",
        "blutdruck systolisch",
        "systolic blood pressure",
        "systolic bp",
    ),
    "diastolic": (
        "diastolisch",
        "diastole",
        "dia",
        "diast",
        "diastolic",
        "dbp",
        "unterer wert",
        "rr dia",
        "diastolischer blutdruck",
        "blutdruck diastolisch",
        "diastolic blood pressure",
        "diastolic bp",
    ),
    "pulse": ("puls", "pulse", "herzfrequenz", "hf", "heart rate", "hr", "bpm", "pulsfrequenz", "pulse rate"),
    "resting_pulse": ("ruhepuls", "ruheherzfrequenz", "resting heart rate", "resting pulse", "resting hr"),
    "weight": ("gewicht", "weight", "koerpergewicht", "body weight"),
    "temperature": ("temperatur", "temp", "temperature", "koerpertemperatur", "body temperature", "fieber"),
    "spo2": ("spo2", "spo₂", "sauerstoff", "sauerstoffsaettigung", "saettigung", "oxygen saturation", "o2 saettigung"),
    "respiratory_rate": ("atemfrequenz", "af", "respiratory rate", "atemzuege", "breathing rate"),
    "height": ("groesse", "koerpergroesse", "height", "body height", "laenge"),
    "bmi": ("bmi", "body mass index", "koerpermasseindex"),
    "note": (
        "notiz",
        "notizen",
        "bemerkung",
        "bemerkungen",
        "kommentar",
        "kommentare",
        "note",
        "notes",
        "comment",
        "comments",
        "anmerkung",
    ),
    "device": ("geraet", "messgeraet", "device", "source device"),
}
UNIT_RE = re.compile(r"(?<![a-z0-9])(kg/m²|kg/m2|1/min|/min|mm ?hg|°c|°f|bpm|lbs|lb|kg|cm|%)(?![a-z0-9])")


# --- options (sent by the wizard) ------------------------------------------------------------------
class ColumnMap(ApiModel):
    index: int = Field(ge=0, le=500)
    field: ImportField | None = None
    slot: str | None = Field(default=None, max_length=32)
    unit: str | None = Field(default=None, max_length=32)


class ImportOptions(ApiModel):
    sheet: str | None = None
    header_row: int | None = Field(default=None, ge=0)  # 0-based; None = detect
    columns: list[ColumnMap] | None = None  # None = detect
    slot_times: dict[str, str] = Field(default_factory=lambda: dict(SLOT_DEFAULTS))
    date_order: Literal["dmy", "mdy", "ymd"] = "dmy"
    timezone: str = "Europe/Berlin"
    default_time: str = "12:00"

    @field_validator("slot_times")
    @classmethod
    def _slot_times(cls, value: dict[str, str]) -> dict[str, str]:
        for key, text in value.items():
            if not TIME_RE.match(text) or len(key) > 32:
                raise ValueError("slot times must be HH:MM")
        return value

    @field_validator("default_time")
    @classmethod
    def _default_time(cls, value: str) -> str:
        if not TIME_RE.match(value):
            raise ValueError("default_time must be HH:MM")
        return value


# --- reading files ---------------------------------------------------------------------------------
@dataclass
class Sheet:
    name: str
    rows: list[list[Any]]


class TableError(ValueError):
    """The file cannot be read as a table (code is a stable snake_case error code)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _trim(rows: list[list[Any]]) -> list[list[Any]]:
    cleaned = []
    for row in rows:
        values = [None if (isinstance(v, str) and not v.strip()) else v for v in row]
        while values and values[-1] is None:
            values.pop()
        cleaned.append(values)
    while cleaned and not cleaned[-1]:
        cleaned.pop()
    return cleaned


def _read_xlsx(data: bytes) -> list[Sheet]:
    from openpyxl import load_workbook

    try:
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # openpyxl raises many types for broken files
        raise TableError("unreadable_file") from exc
    try:
        sheets = []
        for worksheet in workbook.worksheets:
            rows: list[list[Any]] = []
            for index, row in enumerate(worksheet.iter_rows(values_only=True)):
                if index >= MAX_ROWS:
                    break
                rows.append(list(row))
            sheets.append(Sheet(name=worksheet.title, rows=_trim(rows)))
        return sheets
    finally:
        workbook.close()


def _read_xls(data: bytes) -> list[Sheet]:
    import xlrd

    try:
        book = xlrd.open_workbook(file_contents=data)
    except Exception as exc:
        raise TableError("unreadable_file") from exc
    sheets = []
    for sheet in book.sheets():
        rows: list[list[Any]] = []
        for r in range(min(sheet.nrows, MAX_ROWS)):
            row: list[Any] = []
            for c in range(sheet.ncols):
                cell = sheet.cell(r, c)
                if cell.ctype == xlrd.XL_CELL_DATE:
                    row.append(xlrd.xldate_as_datetime(float(cell.value), book.datemode))
                elif cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                    row.append(None)
                else:
                    row.append(cell.value)
            rows.append(row)
        sheets.append(Sheet(name=sheet.name, rows=_trim(rows)))
    return sheets


def _read_csv(data: bytes) -> list[Sheet]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
    sample = text[:8192]
    try:
        delimiter = csv.Sniffer().sniff(sample, delimiters=";,\t|").delimiter
    except csv.Error:
        first = sample.splitlines()[0] if sample else ""
        delimiter = max(";,\t", key=first.count) if first else ";"
    rows = []
    for index, row in enumerate(csv.reader(io.StringIO(text), delimiter=delimiter)):
        if index >= MAX_ROWS:
            break
        rows.append([cell.strip() or None for cell in row])
    return [Sheet(name="CSV", rows=_trim(rows))]


def read_workbook(data: bytes, filename: str) -> tuple[str, list[Sheet]]:
    """Returns ``(file_format, sheets)``. Raises :class:`TableError`."""
    name = filename.lower()
    if data[:2] == b"PK" or name.endswith((".xlsx", ".xlsm")):
        file_format, sheets = "xlsx", _read_xlsx(data)
    elif data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" or name.endswith(".xls"):
        file_format, sheets = "xls", _read_xls(data)
    else:
        if b"\x00" in data[:4096]:
            raise TableError("unreadable_file")
        file_format, sheets = "csv", _read_csv(data)
    sheets = [s for s in sheets if s.rows]
    if not sheets:
        raise TableError("empty_file")
    return file_format, sheets


# --- header detection ------------------------------------------------------------------------------
def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    text = text.replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    return text


TOKEN_ORDER = (
    "systolic",
    "diastolic",
    "resting_pulse",
    "pulse",
    "bmi",
    "weight",
    "temperature",
    "spo2",
    "respiratory_rate",
    "height",
    "note",
    "device",
    "time",
    "date",
)


@dataclass
class HeaderGuess:
    field: str | None
    slot: str | None
    unit: str | None


def guess_header(raw: Any) -> HeaderGuess:
    """Map one header cell to ``(field, slot, unit)`` using German/English synonyms."""
    if raw is None or isinstance(raw, int | float | datetime | date | time):
        return HeaderGuess(None, None, None)
    text = _fold(str(raw)).strip()
    if not text:
        return HeaderGuess(None, None, None)
    unit: str | None = None
    slot: str | None = None
    for inner in re.findall(r"[(\[]([^)\]]*)[)\]]", text):
        inner_clean = inner.strip()
        slot_hit = next((s for s, words in SLOT_WORDS.items() if inner_clean in words), None)
        if slot_hit:
            slot = slot_hit
        elif inner_clean:
            unit = inner_clean
    text = re.sub(r"[(\[][^)\]]*[)\]]", " ", text)
    unit_match = UNIT_RE.search(text)
    if unit_match and text.replace(unit_match.group(0), " ").strip():
        unit = unit or unit_match.group(0)
        text = text[: unit_match.start()] + " " + text[unit_match.end() :]
    text = re.sub(r"[_\-/.:;,|]+", " ", text)
    tokens = [t for t in text.split() if t]
    remaining = []
    for token in tokens:
        slot_hit = next((s for s, words in SLOT_WORDS.items() if token in words), None)
        if slot_hit and slot is None and len(tokens) > 1:
            slot = slot_hit
            continue
        remaining.append(token)
    phrase = " ".join(remaining)
    for name, words in SYNONYMS.items():
        if phrase in words:
            return HeaderGuess(name, slot, unit)
    # token-wise fallback ("Blutdruck sys", "Puls Schläge")
    for name in TOKEN_ORDER:
        words = SYNONYMS[name]
        if any(token in words for token in remaining):
            if (
                name in ("date", "time")
                and len(remaining) > 1
                and {"datum", "date"} & set(remaining)
                and {"uhrzeit", "zeit", "time"} & set(remaining)
            ):
                return HeaderGuess("datetime", slot, unit)
            return HeaderGuess(name, slot, unit)
    return HeaderGuess(None, slot, unit)


@dataclass
class Detection:
    header_row: int
    headers: list[str]
    columns: list[ColumnMap]
    layout: Literal["device", "diary", "generic"]


def _header_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def cell_text(value: Any) -> str | None:
    """Short display text of a cell for the mapping table (dates without midnight, times as HH:MM)."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == time.min else value.isoformat(sep=" ", timespec="minutes")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, time):
        return value.strftime("%H:%M")
    return _header_text(value)[:60] or None


def detect_layout(columns: list[ColumnMap]) -> Literal["device", "diary", "generic"]:
    fields = {c.field for c in columns if c.field}
    if any(c.slot and c.field in ("systolic", "diastolic") for c in columns):
        return "diary"
    if {"systolic", "diastolic"} <= fields and fields & {"date", "datetime"}:
        return "device"
    return "generic"


def detect(sheet: Sheet, header_row: int | None = None) -> Detection:
    """Find the header row (most recognised cells within the first rows) and guess every column."""
    rows = sheet.rows
    if header_row is None:
        best, best_score = 0, -1
        for index, row in enumerate(rows[:HEADER_SCAN_ROWS]):
            score = sum(1 for cell in row if guess_header(cell).field)
            if score > best_score:
                best, best_score = index, score
        header_row = best if best_score >= 1 else 0
    header = rows[header_row] if header_row < len(rows) else []
    width = max((len(r) for r in rows[header_row : header_row + 50]), default=len(header))
    headers = [_header_text(header[i]) if i < len(header) else "" for i in range(width)]
    columns = []
    seen: set[tuple[str, str | None]] = set()
    for index in range(width):
        guess = guess_header(header[index] if index < len(header) else None)
        field_name = guess.field
        if field_name and (field_name, guess.slot) in seen and field_name not in ("note",):
            field_name = None  # second column with the same meaning: leave it to the user
        if field_name:
            seen.add((field_name, guess.slot))
        columns.append(ColumnMap(index=index, field=field_name, slot=guess.slot, unit=guess.unit))  # type: ignore[arg-type]
    if any(c.field == "datetime" for c in columns) and any(c.field == "date" for c in columns):
        for c in columns:
            if c.field == "datetime":
                c.field = None
    return Detection(header_row=header_row, headers=headers, columns=columns, layout=detect_layout(columns))


# --- cell parsing ----------------------------------------------------------------------------------
EXCEL_EPOCH = datetime(1899, 12, 30)
MONTHS = {
    "jan": 1, "januar": 1, "january": 1, "feb": 2, "februar": 2, "february": 2, "maerz": 3, "mrz": 3, "mar": 3,
    "march": 3, "apr": 4, "april": 4, "mai": 5, "may": 5, "jun": 6, "juni": 6, "june": 6, "jul": 7, "juli": 7,
    "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "okt": 10, "oct": 10, "oktober": 10,
    "october": 10, "nov": 11, "november": 11, "dez": 12, "dec": 12, "dezember": 12, "december": 12,
}  # fmt: skip
NUMERIC_DATE_RE = re.compile(r"(\d{1,4})[./-](\d{1,2})[./-](\d{1,4})")
NAMED_DATE_RE = re.compile(r"(\d{1,2})\.?\s*([a-z]+)\.?\s*(\d{2,4})")
TIME_IN_TEXT_RE = re.compile(r"(\d{1,2})\s*[:.h]\s*(\d{2})(?:\s*[:.]\s*(\d{2}))?\s*(am|pm)?")
HOUR_ONLY_RE = re.compile(r"^(\d{1,2})\s*(uhr|h|am|pm)$")


class CellError(ValueError):
    pass


def _year(value: int) -> int:
    if value < 100:
        return 2000 + value if value < 70 else 1900 + value
    return value


def excel_serial(value: float) -> datetime:
    if not 1 <= value < 2_958_466:
        raise CellError("serial out of range")
    return EXCEL_EPOCH + timedelta(days=float(value))


def parse_date(value: Any, order: str = "dmy") -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, bool):
        raise CellError("date")
    if isinstance(value, int | float):
        if 10_000 <= value <= 80_000:
            return excel_serial(float(value)).date()
        raise CellError("date")
    text = _fold(str(value)).strip()
    if not text:
        return None
    match = NUMERIC_DATE_RE.search(text)
    try:
        if match:
            a, b, c = (int(g) for g in match.groups())
            if len(match.group(1)) == 4 or order == "ymd":
                return date(_year(a), b, c)
            if order == "mdy":
                return date(_year(c), a, b)
            return date(_year(c), b, a)
        named = NAMED_DATE_RE.search(text)
        if named and named.group(2) in MONTHS:
            return date(_year(int(named.group(3))), MONTHS[named.group(2)], int(named.group(1)))
    except ValueError as exc:
        raise CellError("date") from exc
    try:
        serial = float(text.replace(",", "."))
    except ValueError:
        raise CellError("date") from None
    if 10_000 <= serial <= 80_000:
        return excel_serial(serial).date()
    raise CellError("date")


def parse_time(value: Any) -> time | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.time().replace(microsecond=0)
    if isinstance(value, time):
        return value.replace(microsecond=0)
    if isinstance(value, bool):
        raise CellError("time")
    if isinstance(value, int | float):
        fraction = float(value) % 1 if value >= 1 else float(value)
        if value >= 1 and fraction == 0 and value < 24:
            return time(int(value), 0)
        seconds = round(fraction * 86400)
        if seconds >= 86400:
            seconds = 86399
        return time(seconds // 3600, (seconds % 3600) // 60, seconds % 60)
    text = _fold(str(value)).strip()
    if not text:
        return None
    match = TIME_IN_TEXT_RE.search(text)
    hour_only = HOUR_ONLY_RE.match(text)
    if match:
        hour, minute, second = int(match.group(1)), int(match.group(2)), int(match.group(3) or 0)
        meridiem = match.group(4)
    elif hour_only:
        hour, minute, second, meridiem = int(hour_only.group(1)), 0, 0, hour_only.group(2)
    else:
        raise CellError("time")
    if meridiem == "pm" and hour < 12:
        hour += 12
    if meridiem == "am" and hour == 12:
        hour = 0
    try:
        return time(hour, minute, second)
    except ValueError as exc:
        raise CellError("time") from exc


def parse_datetime(value: Any, order: str = "dmy") -> tuple[date | None, time | None]:
    if value is None:
        return None, None
    if isinstance(value, datetime):
        return value.date(), value.time().replace(microsecond=0)
    if isinstance(value, int | float) and not isinstance(value, bool):
        moment = excel_serial(float(value))
        return moment.date(), moment.time().replace(microsecond=0)
    text = str(value).strip()
    if not text:
        return None, None
    try:
        serial = float(text.replace(",", "."))
    except ValueError:
        serial = None
    if serial is not None and 10_000 <= serial <= 80_000:
        moment = excel_serial(serial)
        return moment.date(), moment.time().replace(microsecond=0)
    iso = text.replace("Z", "+00:00")
    try:
        moment = datetime.fromisoformat(iso)
        return moment.date(), moment.time().replace(microsecond=0)
    except ValueError:
        pass
    day = parse_date(text, order)
    match = NUMERIC_DATE_RE.search(_fold(text)) or NAMED_DATE_RE.search(_fold(text))
    rest = _fold(text)[match.end() :] if match else ""
    return day, (parse_time(rest) if rest.strip() else None)


def parse_number(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise CellError("number")
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, datetime | date | time):
        raise CellError("number")
    text = str(value).strip().replace("−", "-")
    if not text or text in ("-", "–", "—"):
        return None
    if "," in text and "." in text:
        text = text.replace(".", "").replace(",", ".") if text.rfind(",") > text.rfind(".") else text.replace(",", "")
    else:
        text = text.replace(",", ".")
    match = re.match(r"^[+-]?\d+(\.\d+)?", text)
    if not match:
        raise CellError("number")
    rest = text[match.end() :].strip()
    if rest and re.match(r"^[\d/]", rest):
        raise CellError("number")
    return float(match.group(0))


# --- normalisation ---------------------------------------------------------------------------------
@dataclass
class ImportRow:
    row: int  # 1-based row number as shown in the spreadsheet
    slot: str | None
    type: str
    at: datetime | None
    values: dict[str, float | None]
    units: dict[str, str | None]
    note: str | None = None
    device: str | None = None
    errors: list[str] = field(default_factory=list)
    status: Literal["new", "duplicate", "error"] = "new"
    duplicate_of: str | None = None


def _hhmm(text: str) -> time:
    hour, minute = text.split(":")
    return time(int(hour), int(minute))


def _cell(row: list[Any], index: int) -> Any:
    return row[index] if index < len(row) else None


def _text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value).strip()
    return text[:500] or None


def normalize(session: Session, sheet: Sheet, options: ImportOptions, person_id: str) -> list[ImportRow]:
    """Turn the sheet into validated measurement rows (``new`` / ``duplicate`` / ``error``)."""
    if options.columns is None or options.header_row is None:
        raise ValueError("options must be complete (run detect first)")
    tz = zone(options.timezone)
    columns = [c for c in options.columns if c.field]
    by_field: dict[str, list[ColumnMap]] = {}
    for column in columns:
        by_field.setdefault(column.field or "", []).append(column)
    codes: dict[str, ObservationCode | None] = {}
    seen: dict[tuple[str, datetime, tuple[Any, ...]], int] = {}
    out: list[ImportRow] = []
    for offset, row in enumerate(sheet.rows[options.header_row + 1 :]):
        row_no = options.header_row + offset + 2
        if not any(v is not None for v in row):
            continue
        row_errors: list[str] = []
        day: date | None = None
        clock: time | None = None
        try:
            for column in by_field.get("datetime", []):
                day, clock = parse_datetime(_cell(row, column.index), options.date_order)
            for column in by_field.get("date", []):
                day = parse_date(_cell(row, column.index), options.date_order) or day
            for column in by_field.get("time", []):
                clock = parse_time(_cell(row, column.index)) or clock
        except CellError as exc:
            row_errors.append(f"invalid_{exc.args[0]}")
        note = " · ".join(t for c in by_field.get("note", []) if (t := _text(_cell(row, c.index)))) or None
        device = next((t for c in by_field.get("device", []) if (t := _text(_cell(row, c.index)))), None)
        slots: dict[str | None, dict[str, tuple[Any, ColumnMap]]] = {}
        for column in columns:
            if column.field in VALUE_FIELDS:
                value = _cell(row, column.index)
                if value is not None:
                    slots.setdefault(column.slot, {})[column.field] = (value, column)
        if not slots:
            continue  # e.g. a diary day without measurements
        for slot, cells in slots.items():
            groups: list[tuple[str, dict[str, tuple[Any, ColumnMap]]]] = []
            bp_cells = {k: v for k, v in cells.items() if k in ("systolic", "diastolic")}
            if bp_cells:
                if "pulse" in cells:
                    bp_cells["pulse"] = cells["pulse"]
                groups.append(("bp", bp_cells))
            for field_name, cell in cells.items():
                if field_name in ("systolic", "diastolic") or (field_name == "pulse" and bp_cells):
                    continue
                groups.append((VALUE_FIELDS[field_name][0], {field_name: cell}))
            for type_slug, group in groups:
                vtype = VITAL_TYPES[type_slug]
                item = ImportRow(
                    row=row_no, slot=slot, type=type_slug, at=None, values={}, units={}, note=note, device=device
                )
                item.errors.extend(row_errors)
                for field_name, (raw, column) in group.items():
                    key = "pulse" if type_slug == "bp" and field_name == "pulse" else VALUE_FIELDS[field_name][1]
                    try:
                        item.values[key] = parse_number(raw)
                    except CellError:
                        item.errors.append(f"invalid_number:{key}")
                    item.units[key] = column.unit
                if day is None:
                    if not row_errors:
                        item.errors.append("missing_date")
                else:
                    if slot is not None:
                        moment = _hhmm(options.slot_times.get(slot, options.default_time))
                    else:
                        moment = clock or _hhmm(options.default_time)
                    item.at = datetime.combine(day, moment, tzinfo=tz).astimezone(UTC)
                _validate(session, item, vtype, codes, person_id)
                if item.status == "new" and item.at is not None:
                    key_tuple = (type_slug, item.at, tuple(sorted(item.values.items())))
                    if key_tuple in seen:
                        item.status = "duplicate"
                    else:
                        seen[key_tuple] = row_no
                out.append(item)
    return out


def _validate(
    session: Session, item: ImportRow, vtype: Any, codes: dict[str, ObservationCode | None], person_id: str
) -> None:
    prepared = []
    for component in vtype.components:
        value = item.values.get(component.key)
        if value is None:
            if component.required and not any(e.endswith(f":{component.key}") for e in item.errors):
                item.errors.append(f"missing:{component.key}")
            continue
        if component.code not in codes:
            codes[component.code] = session.get(ObservationCode, component.code)
        code = codes[component.code]
        if code is None:
            item.errors.append(f"unknown_code:{component.key}")
            continue
        try:
            prepared.append(prepare_value(session, code, component.key, value, _unit(item.units.get(component.key))))
        except MeasurementError as exc:
            item.errors.append(f"{exc.code}:{component.key}")
    if item.errors:
        item.status = "error"
        return
    if item.at is None or not prepared:
        item.status = "error"
        return
    duplicates = [find_same_measurement(session, person_id, p.code.id, item.at, p.canonical) for p in prepared]
    if all(d is not None for d in duplicates):
        item.status = "duplicate"
        first = duplicates[0]
        item.duplicate_of = (first.group_id or first.id) if first is not None else None


def _unit(text: str | None) -> str | None:
    """Header units like "1/min", "mmhg", "°c" -> spelling understood by the unit aliases."""
    if not text:
        return None
    cleaned = text.strip()
    return {"mmhg": "mmHg", "mm hg": "mmHg", "°c": "°C", "°f": "°F", "kg/m²": "kg/m²"}.get(cleaned, cleaned)
