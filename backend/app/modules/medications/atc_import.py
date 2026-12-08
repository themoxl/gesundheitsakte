"""Import of the official German ATC classification (ATC-GM, BfArM / WIdO) - ``app import-atc <path>``.

The file is downloaded by the user from the BfArM ("ATC-Klassifikation mit DDD-Angaben, amtliche Fassung")
and never committed (catalog/atc/README.md). Accepted formats: ``.xlsx`` (openpyxl), ``.xls`` (xlrd),
``.csv``/``.txt`` (delimiter ``;``, tab or ``,``; UTF-8 or Windows-1252) and fixed-width text lines
(``<code> <name>``). Column detection is heuristic: the first cell that looks like an ATC code is the code,
the next non-empty text cell the name; further cells (DDD, unit, route, notes) are kept unchanged in
``extra``. Names are not logged.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterable, Iterator
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.modules.medications.models import AtcCode

ATC_RE = re.compile(r"^[ABCDGHJLMNPRSV](\d{2}([A-Z]([A-Z](\d{2})?)?)?)?$")
_FIXED_WIDTH = re.compile(r"^\s*([ABCDGHJLMNPRSV]\d{2}(?:[A-Z](?:[A-Z](?:\d{2})?)?)?)\s+(.+?)\s*$")
LEVEL_BY_LENGTH = {1: 1, 3: 2, 4: 3, 5: 4, 7: 5}


class AtcImportError(ValueError):
    pass


def atc_level(code: str) -> int:
    return LEVEL_BY_LENGTH.get(len(code), 0)


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return re.sub(r"\s+", " ", str(value)).strip()


def _rows_xlsx(path: Path) -> Iterator[list[str]]:
    from openpyxl import load_workbook

    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        for sheet in workbook.worksheets:
            for row in sheet.iter_rows(values_only=True):
                yield [_cell(v) for v in row]
    finally:
        workbook.close()


def _rows_xls(path: Path) -> Iterator[list[str]]:
    import xlrd

    book = xlrd.open_workbook(str(path))
    for sheet in book.sheets():
        for index in range(sheet.nrows):
            yield [_cell(v) for v in sheet.row_values(index)]


def _decode(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def _rows_text(path: Path) -> Iterator[list[str]]:
    text = _decode(path.read_bytes())
    sample = text[:20000]
    delimiter = max((";", "\t", ","), key=sample.count)
    if sample.count(delimiter) < 2:
        for line in text.splitlines():
            match = _FIXED_WIDTH.match(line)
            if match:
                yield [match.group(1), match.group(2)]
        return
    for row in csv.reader(io.StringIO(text), delimiter=delimiter):
        yield [_cell(v) for v in row]


def read_rows(path: Path) -> Iterator[list[str]]:
    suffix = path.suffix.lower()
    if suffix in (".xlsx", ".xlsm"):
        return _rows_xlsx(path)
    if suffix == ".xls":
        return _rows_xls(path)
    if suffix in (".csv", ".txt", ".tsv"):
        return _rows_text(path)
    raise AtcImportError(f"unsupported file type {suffix!r} (xlsx, xls, csv, txt)")


def parse_rows(rows: Iterable[list[str]]) -> dict[str, tuple[str, list[str]]]:
    """``{code: (name, extra)}``; the first occurrence of a code wins (header and empty rows are skipped)."""
    out: dict[str, tuple[str, list[str]]] = {}
    for row in rows:
        cells = [c for c in row if c is not None]
        index = next((i for i, c in enumerate(cells) if ATC_RE.match(c.replace(" ", ""))), None)
        if index is None:
            continue
        code = cells[index].replace(" ", "")
        rest = [c for c in cells[index + 1 :] if c]
        name_index = next((i for i, c in enumerate(rest) if re.search(r"[A-Za-zÄÖÜäöüß]{2}", c)), None)
        if name_index is None:
            continue
        name = rest[name_index][:500]
        extra = [c[:200] for c in rest[:name_index] + rest[name_index + 1 :]][:12]
        out.setdefault(code, (name, extra))
    return out


def import_atc(session: Session, path: Path, *, source_version: str | None = None, replace: bool = False) -> int:
    """Upsert all codes of the file. Caller commits. Returns the number of codes."""
    if not path.is_file():
        raise AtcImportError("file not found")
    parsed = parse_rows(read_rows(path))
    if not parsed:
        raise AtcImportError("no ATC codes found in the file")
    if replace:
        session.execute(delete(AtcCode))
    existing = (
        {a.code: a for a in session.scalars(select(AtcCode).where(AtcCode.code.in_(list(parsed))))}
        if not replace
        else {}
    )
    for code, (name, extra) in parsed.items():
        row = existing.get(code)
        if row is None:
            session.add(
                AtcCode(code=code, name=name, level=atc_level(code), extra=extra, source_version=source_version)
            )
        else:
            row.name, row.level, row.extra, row.source_version = name, atc_level(code), extra, source_version
    session.flush()
    return len(parsed)
