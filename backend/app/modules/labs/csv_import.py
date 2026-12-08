"""CSV import: the ``Labor-CSV`` skill format plus generic wide/long tables with a column mapping.

``Labor-CSV`` writes ``Parameter;Einheit;Normbereich;Wert_<Datum>;…;Status;Analyse_Internet;
Analyse_Verknuepfung;Empfehlung`` (semicolon, decimal comma, ranges like ``2.9-4.9`` or ``bis 129``).
Only the printed columns are imported: ``Status`` is the skill's own judgement and the analysis/recommendation
columns are AI text - both are ignored on purpose (no interpretations in the record).

The importer only builds a :class:`LabReportPayload`; normalisation, checks and writing happen in the capture
schema, so a CSV goes through the same review as an extracted PDF.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass, field
from datetime import date

from app.modules.labs.capture import LabItem, LabReportPayload
from app.modules.labs.normalize import parse_date
from app.modules.labs.schemas import CsvMapping

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 5000

NAME_HEADERS = ("parameter", "analyt", "analysis", "test", "untersuchung", "bezeichnung", "name", "laborwert", "code")
UNIT_HEADERS = ("einheit", "unit", "einh", "units", "dimension")
REFERENCE_HEADERS = (
    "normbereich",
    "referenzbereich",
    "referenz",
    "referenzwert",
    "norm",
    "normwert",
    "normalwert",
    "reference",
    "reference range",
    "ref",
)
VALUE_HEADERS = ("wert", "ergebnis", "befund", "value", "result", "messwert")
DATE_HEADERS = ("datum", "date", "abnahmedatum", "entnahmedatum", "abnahme", "entnahme", "collected")
FLAG_HEADERS = ("flag", "kennzeichen", "markierung", "h/l", "hl")
# Labor-CSV: skill judgement + AI analysis -> never imported
IGNORED_HEADERS = ("status", "analyse_internet", "analyse_verknuepfung", "analyse_verknüpfung", "empfehlung")
_WERT_RE = re.compile(r"^wert[\s_:-]*(?P<rest>.+)$", re.IGNORECASE)


class CsvError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class ParsedCsv:
    format: str  # bloodwork | wide | long | unknown
    delimiter: str
    encoding: str
    headers: list[str]
    rows: list[list[str]]
    mapping: CsvMapping | None
    ignored: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    sha256: str = ""


def decode(data: bytes) -> tuple[str, str]:
    if len(data) > MAX_BYTES:
        raise CsvError("file_too_large", "CSV file is too large")
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1"), "latin-1"


def sniff_delimiter(text: str) -> str:
    first = next((line for line in text.splitlines() if line.strip()), "")
    counts = {d: first.count(d) for d in (";", "\t", ",", "|")}
    best = max(counts, key=lambda d: counts[d])
    return best if counts[best] else ";"


def _key(header: str) -> str:
    return re.sub(r"\s+", " ", header.strip().casefold())


def _find(headers: list[str], names: tuple[str, ...]) -> str | None:
    for header in headers:
        if _key(header) in names:
            return header
    return None


def detect_mapping(headers: list[str], today: date | None = None) -> tuple[str, CsvMapping | None, list[str]]:
    """Guess format and mapping from the header row. Returns ``(format, mapping, ignored_columns)``."""
    ignored = [h for h in headers if _key(h) in IGNORED_HEADERS or _key(h).startswith("analyse")]
    name = _find(headers, NAME_HEADERS)
    unit = _find(headers, UNIT_HEADERS)
    reference = _find(headers, REFERENCE_HEADERS)
    flag = _find(headers, FLAG_HEADERS)
    value_columns: dict[str, date] = {}
    bloodwork = False
    for header in headers:
        if header in (name, unit, reference, flag) or header in ignored:
            continue
        match = _WERT_RE.match(header.strip())
        day = parse_date(match.group("rest"), today) if match else parse_date(header, today)
        if day is not None:
            value_columns[header] = day
            bloodwork = bloodwork or bool(match)
    if name is None and headers:
        name = headers[0]
    if name is None:
        return "unknown", None, ignored
    if value_columns:
        fmt = "bloodwork" if bloodwork and _key(name) == "parameter" else "wide"
        return (
            fmt,
            CsvMapping(name=name, unit=unit, reference=reference, flag=flag, value_columns=value_columns),
            ignored,
        )
    value = _find(headers, VALUE_HEADERS)
    if value is None:
        return "unknown", CsvMapping(name=name, unit=unit, reference=reference, flag=flag), ignored
    return (
        "long",
        CsvMapping(
            name=name, unit=unit, reference=reference, flag=flag, value=value, date=_find(headers, DATE_HEADERS)
        ),
        ignored,
    )


def parse_csv(data: bytes, *, delimiter: str | None = None, today: date | None = None) -> ParsedCsv:
    text, encoding = decode(data)
    delimiter = delimiter or sniff_delimiter(text)
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows: list[list[str]] = []
    headers: list[str] = []
    for row in reader:
        cells = [c.strip() for c in row]
        if not any(cells):
            continue
        if not headers:
            headers = cells
            continue
        rows.append(cells)
        if len(rows) > MAX_ROWS:
            raise CsvError("too_many_rows", "CSV file has too many rows")
    if not headers:
        raise CsvError("empty_csv", "CSV file is empty")
    fmt, mapping, ignored = detect_mapping(headers, today)
    return ParsedCsv(
        format=fmt,
        delimiter=delimiter,
        encoding=encoding,
        headers=headers,
        rows=rows,
        mapping=mapping,
        ignored=ignored,
        sha256=hashlib.sha256(data).hexdigest(),
    )


def _cell(row: list[str], headers: list[str], header: str | None) -> str | None:
    if header is None or header not in headers:
        return None
    index = headers.index(header)
    value = row[index].strip() if index < len(row) else ""
    return value or None


def build_payload(
    parsed: ParsedCsv,
    mapping: CsvMapping,
    *,
    lab_name: str | None = None,
    today: date | None = None,
) -> tuple[LabReportPayload, list[str]]:
    """Rows -> one item per (parameter, date) with a value. Unknown mapping headers raise :class:`CsvError`."""
    headers = parsed.headers
    for header in [mapping.name, mapping.unit, mapping.reference, mapping.flag, mapping.value, mapping.date]:
        if header is not None and header not in headers:
            raise CsvError("unknown_column", "Mapped column not found in the CSV header")
    for header in mapping.value_columns:
        if header not in headers:
            raise CsvError("unknown_column", "Mapped column not found in the CSV header")
    if not mapping.value_columns and mapping.value is None:
        raise CsvError("no_value_column", "No value column mapped")
    warnings: list[str] = []
    items: list[LabItem] = []
    for row in parsed.rows:
        name = _cell(row, headers, mapping.name)
        if not name:
            continue
        unit = _cell(row, headers, mapping.unit)
        reference = _cell(row, headers, mapping.reference)
        flag = _cell(row, headers, mapping.flag)
        if mapping.value_columns:
            for header, day in mapping.value_columns.items():
                value = _cell(row, headers, header)
                if value is None:
                    continue
                items.append(
                    LabItem(
                        raw_name=name[:200],
                        raw_value=value[:100],
                        raw_unit=unit[:64] if unit else None,
                        raw_reference=reference[:120] if reference else None,
                        raw_flag=flag[:16] if flag else None,
                        raw_date=header[:40],
                        collected_on=day,
                    )
                )
        else:
            value = _cell(row, headers, mapping.value)
            if value is None:
                continue
            raw_date = _cell(row, headers, mapping.date)
            day = parse_date(raw_date, today) if raw_date else mapping.default_date
            if raw_date and day is None:
                warnings.append("date_unparsed")
            items.append(
                LabItem(
                    raw_name=name[:200],
                    raw_value=value[:100],
                    raw_unit=unit[:64] if unit else None,
                    raw_reference=reference[:120] if reference else None,
                    raw_flag=flag[:16] if flag else None,
                    raw_date=raw_date[:40] if raw_date else None,
                    collected_on=day,
                )
            )
    if not items:
        warnings.append("no_values")
    payload = LabReportPayload(
        lab_name=lab_name,
        source="csv",
        source_key=parsed.sha256[:32] if parsed.sha256 else None,
        collected_on=mapping.default_date,
        items=items,
    )
    return payload, sorted(set(warnings))


def payload_dates(payload: LabReportPayload) -> list[date]:
    return sorted({i.collected_on for i in payload.items if i.collected_on})
