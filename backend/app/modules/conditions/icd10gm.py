"""ICD-10-GM import (BfArM) and lookups.

Supported inputs (``app import-icd10gm <path>``):

* **ClaML XML** (``icd10gm<year>syst_claml_<date>.xml``): ``<Class kind="category" code="J45.0">`` with
  ``<Rubric kind="preferred"><Label>…</Label>``. Parsed with ``defusedxml`` (no external entities).
* **Plain-text "Systematik" export** (``icd10gm<year>syst_kodes.txt``): semicolon separated, field 2 = place
  in the tree (T/N), field 7 = code without dagger/asterisk/exclamation mark, field 9 = class title.
* Simple ``CODE;Title`` / ``CODE<TAB>Title`` / ``CODE Title`` lines (hand-made subsets).
* A ``.zip`` containing one of the above (the BfArM download format).

Wording is imported unchanged (licence: amtliches Werk, source notice required - catalog/icd10gm/NOTICE).
"""

from __future__ import annotations

import io
import logging
import re
import zipfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from defusedxml import ElementTree as SafeET
from sqlalchemy import delete, func, insert, or_, select
from sqlalchemy.orm import Session

from app.modules.conditions.models import Icd10gmCode, Icd10gmImport

log = logging.getLogger(__name__)

CODE_RE = re.compile(r"^[A-Z]\d{2}(?:\.\d{1,2})?$")
BASE_CODE_RE = re.compile(r"([A-Z])\s?(\d{2})(?:\.(\d{1,2}))?")
_MARKS = str.maketrans("", "", "+*!†‡-")
_SIMPLE_LINE = re.compile(r"^([A-Z]\d{2}(?:\.\d{1,2})?)[\s;\t,|]+(.+)$")
_YEAR = re.compile(r"icd[-_ ]?10[-_ ]?gm[-_ ]?(\d{4})", re.IGNORECASE)


class Icd10gmImportError(ValueError):
    """Unreadable or empty input file."""


@dataclass(frozen=True)
class ParsedCode:
    code: str
    title: str
    terminal: bool | None = None


@dataclass(frozen=True)
class ImportResult:
    count: int
    version: str
    source_format: str


def compact(code: str) -> str:
    return code.replace(".", "")


def base_code(printed: str | None) -> str | None:
    """Official code inside a code *as printed*: ``"J45.0 G"`` -> ``"J45.0"``, ``"m54.5r"`` -> ``"M54.5"``."""
    if not printed:
        return None
    match = BASE_CODE_RE.search(printed.upper())
    if match is None:
        return None
    letter, digits, sub = match.groups()
    return f"{letter}{digits}.{sub}" if sub else f"{letter}{digits}"


def _clean_code(raw: str) -> str:
    return raw.strip().translate(_MARKS).rstrip(".").upper()


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def parse_text(text: str) -> Iterator[ParsedCode]:
    """Plain-text Systematik (``_kodes.txt``) or simple ``CODE<sep>Title`` lines."""
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if ";" in line:
            fields = [f.strip() for f in line.split(";")]
            if len(fields) >= 9:
                for candidate in (fields[6], fields[5], fields[7]):
                    code = _clean_code(candidate)
                    if CODE_RE.match(code):
                        terminal = {"T": True, "N": False}.get(fields[1].upper())
                        if fields[8]:
                            yield ParsedCode(code=code, title=fields[8], terminal=terminal)
                        break
                continue
            code = _clean_code(fields[0])
            if len(fields) >= 2 and CODE_RE.match(code) and fields[1]:
                yield ParsedCode(code=code, title=fields[1])
            continue
        match = _SIMPLE_LINE.match(line)
        if match:
            yield ParsedCode(code=match.group(1), title=match.group(2).strip())


def _label_text(element: object) -> str:
    texts = getattr(element, "itertext", None)
    raw = "".join(texts()) if texts else ""
    return re.sub(r"\s+", " ", raw).strip()


def parse_claml(stream: io.BufferedIOBase | io.BytesIO) -> tuple[list[ParsedCode], str]:
    """ClaML: categories only (chapters/blocks are not codes). Returns ``(codes, version)``."""
    codes: list[ParsedCode] = []
    version = ""
    try:
        for _event, element in SafeET.iterparse(stream, events=("end",)):
            tag = element.tag.rsplit("}", 1)[-1]
            if tag == "Title" and not version:
                version = element.get("version", "") or ""
            elif tag == "Class":
                if element.get("kind") == "category":
                    code = _clean_code(element.get("code", ""))
                    title = ""
                    has_children = False
                    for child in element:
                        child_tag = child.tag.rsplit("}", 1)[-1]
                        if child_tag == "SubClass":
                            has_children = True
                        elif child_tag == "Rubric" and child.get("kind") == "preferred" and not title:
                            label = next((c for c in child if c.tag.rsplit("}", 1)[-1] == "Label"), None)
                            title = _label_text(label) if label is not None else ""
                    if CODE_RE.match(code) and title:
                        codes.append(ParsedCode(code=code, title=title, terminal=not has_children))
                element.clear()
    except SafeET.ParseError as exc:
        raise Icd10gmImportError(f"invalid ClaML XML ({exc})") from exc
    return codes, version


def _looks_like_xml(data: bytes) -> bool:
    head = data[:512].lstrip(b"\xef\xbb\xbf \t\r\n")
    return head.startswith(b"<?xml") or head.startswith(b"<ClaML") or head.startswith(b"<!DOCTYPE")


def read_codes(path: Path) -> tuple[list[ParsedCode], str, str]:
    """Parse a file (or zip) into codes. Returns ``(codes, version, source_format)``."""
    if not path.is_file():
        raise Icd10gmImportError(f"file not found: {path.name}")
    version_hint = m.group(1) if (m := _YEAR.search(path.name)) else ""
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            xml = [n for n in names if n.lower().endswith(".xml")]
            kodes = [n for n in names if n.lower().endswith("_kodes.txt")] or [
                n for n in names if n.lower().endswith(".txt") and "kode" in n.lower()
            ]
            pick = xml[0] if xml else (kodes[0] if kodes else None)
            if pick is None:
                raise Icd10gmImportError("zip contains neither ClaML XML nor a *_kodes.txt file")
            data = archive.read(pick)
            version_hint = version_hint or (m.group(1) if (m := _YEAR.search(pick)) else "")
    else:
        data = path.read_bytes()
    if _looks_like_xml(data):
        codes, version = parse_claml(io.BytesIO(data))
        return codes, version or version_hint, "claml"
    return list(parse_text(_decode(data))), version_hint, "text"


def _unique(codes: Iterable[ParsedCode]) -> list[ParsedCode]:
    seen: dict[str, ParsedCode] = {}
    for item in codes:
        seen.setdefault(item.code, item)
    return list(seen.values())


def import_codes(
    session: Session, codes: list[ParsedCode], *, version: str, source_format: str, filename: str = ""
) -> ImportResult:
    """Replace the local ICD-10-GM table. Caller commits."""
    unique = _unique(codes)
    if not unique:
        raise Icd10gmImportError("no ICD-10-GM codes found in the file")
    session.execute(delete(Icd10gmCode))
    rows = [
        {
            "code": c.code,
            "code_compact": compact(c.code),
            "title": c.title[:500],
            "title_search": c.title.casefold()[:500],
            "terminal": c.terminal,
            "version": version,
        }
        for c in unique
    ]
    for start in range(0, len(rows), 2000):
        session.execute(insert(Icd10gmCode), rows[start : start + 2000])
    session.add(Icd10gmImport(version=version, source_format=source_format, filename=filename, count=len(rows)))
    session.flush()
    log.info("ICD-10-GM import: %d codes (%s)", len(rows), source_format)
    return ImportResult(count=len(rows), version=version, source_format=source_format)


def import_file(session: Session, path: Path, version: str | None = None) -> ImportResult:
    codes, detected, source_format = read_codes(path)
    return import_codes(session, codes, version=version or detected, source_format=source_format, filename=path.name)


# --- lookups ---------------------------------------------------------------------------------------
def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


_CODE_PREFIX = re.compile(r"^[A-Za-z]\d{0,2}(?:\.?\d{0,2})?$")


def search_codes(session: Session, query: str, limit: int = 20) -> list[Icd10gmCode]:
    query = query.strip()
    if not query:
        return []
    stmt = select(Icd10gmCode)
    if _CODE_PREFIX.match(query):
        prefix = _escape_like(query.upper())
        stmt = stmt.where(
            or_(
                Icd10gmCode.code.like(f"{prefix}%", escape="\\"),
                Icd10gmCode.code_compact.like(f"{compact(prefix)}%", escape="\\"),
            )
        )
        stmt = stmt.order_by(func.length(Icd10gmCode.code), Icd10gmCode.code)
    else:
        for word in query.casefold().split():
            stmt = stmt.where(Icd10gmCode.title_search.like(f"%{_escape_like(word)}%", escape="\\"))
        stmt = stmt.order_by(func.length(Icd10gmCode.title), Icd10gmCode.code)
    return list(session.scalars(stmt.limit(limit)))


def titles_for(session: Session, printed_codes: Iterable[str | None]) -> dict[str, str]:
    """``{base code: official title}`` for codes as printed (only those present in the imported table)."""
    bases = {b for c in printed_codes if (b := base_code(c))}
    if not bases:
        return {}
    rows = session.execute(select(Icd10gmCode.code, Icd10gmCode.title).where(Icd10gmCode.code.in_(bases)))
    return {code: title for code, title in rows}


def code_count(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(Icd10gmCode)) or 0


def latest_import(session: Session) -> Icd10gmImport | None:
    return session.scalar(select(Icd10gmImport).order_by(Icd10gmImport.imported_at.desc()).limit(1))
