"""Deterministic parser for package codes (plan.md §10). The browser scanner sends the raw string unchanged.

Supported:

* **IFA DataMatrix** (securPharm, ISO/IEC 15434 format 06): ``[)>␞06␝9N<PPN>␝1T<batch>␝D<YYMMDD>␝S<serial>␞␄``
  Data identifiers: ``9N`` PPN (12), ``8P`` GTIN (14), ``1T`` batch, ``D`` expiry (``DD=00`` = month only),
  ``16D`` production date (YYYYMMDD), ``S`` serial. Order of the fields is free.
* **GS1 DataMatrix** (element string, FNC1 = ``␝``; optional ``]d2`` symbology prefix or ISO 15434 format
  ``05``; also the human readable ``(01)…(17)…`` form): AIs ``01`` GTIN/NTIN, ``17`` expiry, ``10`` batch,
  ``21`` serial, ``710`` NHRN Germany (PZN), ``11`` production date, others are kept as unknown.
* **Code 39 PZN** (OTC packs): ``-`` + PZN (7 or 8 digits incl. mod-11 check digit), optionally ``PZN``.
* **EAN-13 / GTIN** with the IFA prefix ``4150`` (NTIN) -> PZN; other GTINs are kept as GTIN only.

Separators may arrive as control characters or as visible replacements (``<GS>``, ``{GS}``, ``␝``, ``\\x1d``).
The raw string is not logged.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Literal

from pydantic import Field

from app.i18n import translator
from app.modules.medcommon.codes import (
    is_valid_gtin,
    is_valid_ppn,
    is_valid_pzn,
    normalize_pzn,
    pzn_from_gtin,
    pzn_from_ppn,
)
from app.modules.medcommon.expiry import ExpiryError, ExpiryPrecision, parse_yymmdd
from app.schemas import ApiModel

t = translator(__package__)

RS, GS, EOT = "\x1e", "\x1d", "\x04"
ScanFormat = Literal["ifa", "gs1", "code39", "ean", "unknown"]
CheckStatus = Literal["ok", "warn", "fail"]

_REPLACEMENTS = {
    RS: ("<RS>", "{RS}", "␞", "\\x1e", "\\u001e", "[RS]"),
    GS: ("<GS>", "{GS}", "␝", "\\x1d", "\\u001d", "[GS]", "<FNC1>", "{FNC1}"),
    EOT: ("<EOT>", "{EOT}", "␄", "\\x04", "\\u0004", "[EOT]"),
}
IFA_HEADER = "[)>" + RS + "06" + GS
ISO_FORMAT_05 = "[)>" + RS + "05" + GS
IFA_IDENTIFIERS = ("16D", "9N", "8P", "1T", "D", "S")  # longest first ("16D" before "D")

# GS1 application identifiers: fixed length (data length) or variable (max length)
GS1_FIXED: dict[str, int] = {
    "00": 18,
    "01": 14,
    "02": 14,
    "11": 6,
    "12": 6,
    "13": 6,
    "15": 6,
    "16": 6,
    "17": 6,
    "20": 2,
}
GS1_VARIABLE: dict[str, int] = {
    "10": 20,
    "21": 20,
    "22": 20,
    "30": 8,
    "37": 8,
    "240": 30,
    "241": 30,
    "710": 20,
    "711": 20,
    "712": 20,
    "713": 20,
    "714": 20,
    "715": 20,
    **{str(n): 90 for n in range(90, 100)},
}
GS1_FIXED_4: dict[str, int] = {"7003": 10}


class ScanCheck(ApiModel):
    rule: str  # pzn_check_digit | ppn_check_digit | gtin_check_digit | expiry_valid | separators | format
    status: CheckStatus
    message: str


class PackageScan(ApiModel):
    """Parsed package code. ``expiry`` is the last day of the month when ``expiry_precision == "month"``."""

    format: ScanFormat
    pzn: str | None = None
    ppn: str | None = None
    gtin: str | None = None
    batch: str | None = None
    serial: str | None = None
    expiry: date | None = None
    expiry_precision: ExpiryPrecision | None = None
    production_date: date | None = None
    nhrn: str | None = None
    unknown_fields: list[str] = Field(default_factory=list)
    checks: list[ScanCheck] = Field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.format != "unknown" and not any(c.status == "fail" for c in self.checks)


def normalize_separators(raw: str) -> str:
    text = raw.replace("\r", "").replace("\n", "")
    for char, replacements in _REPLACEMENTS.items():
        for replacement in replacements:
            text = text.replace(replacement, char)
    return text


def _check(scan: PackageScan, rule: str, status: CheckStatus, lang: str, **params: object) -> None:
    scan.checks.append(ScanCheck(rule=rule, status=status, message=t(f"checks.{rule}.{status}", lang, **params)))


def _check_pzn(scan: PackageScan, lang: str) -> None:
    if scan.pzn is None:
        return
    _check(scan, "pzn_check_digit", "ok" if is_valid_pzn(scan.pzn) else "fail", lang)


def _set_expiry(scan: PackageScan, text: str, today: date, lang: str) -> None:
    try:
        scan.expiry, scan.expiry_precision = parse_yymmdd(text, today)
    except ExpiryError:
        _check(scan, "expiry_valid", "fail", lang)
        return
    _check(scan, "expiry_valid", "ok", lang)


def _parse_ifa(body: str, today: date, lang: str) -> PackageScan:
    scan = PackageScan(format="ifa")
    body = body.split(RS)[0].rstrip(EOT)
    for field in (f for f in body.split(GS) if f):
        identifier = next((di for di in IFA_IDENTIFIERS if field.startswith(di)), None)
        if identifier is None:
            scan.unknown_fields.append(field[:3])
            continue
        value = field[len(identifier) :]
        if identifier == "9N":
            scan.ppn = value
            _check(scan, "ppn_check_digit", "ok" if is_valid_ppn(value) else "fail", lang)
            scan.pzn = pzn_from_ppn(value)
        elif identifier == "8P":
            scan.gtin = value
            _check(scan, "gtin_check_digit", "ok" if is_valid_gtin(value) else "fail", lang)
            scan.pzn = scan.pzn or pzn_from_gtin(value)
        elif identifier == "1T":
            scan.batch = value
        elif identifier == "D":
            _set_expiry(scan, value, today, lang)
        elif identifier == "16D":
            if re.fullmatch(r"\d{8}", value):
                try:
                    scan.production_date = date(int(value[:4]), int(value[4:6]), int(value[6:]))
                except ValueError:
                    scan.unknown_fields.append("16D")
        elif identifier == "S":
            scan.serial = value
    _check_pzn(scan, lang)
    if scan.ppn is None and scan.gtin is None:
        _check(scan, "product_code", "fail", lang)
    return scan


def _match_ai(body: str, position: int) -> str | None:
    if body[position : position + 4] in GS1_FIXED_4:
        return body[position : position + 4]
    if body[position : position + 3] in GS1_VARIABLE:
        return body[position : position + 3]
    two = body[position : position + 2]
    if two in GS1_FIXED or two in GS1_VARIABLE:
        return two
    return None


def _gs1_fields(body: str) -> tuple[list[tuple[str, str]], bool]:
    """Split a GS1 element string into ``(ai, value)``. Second value: separators looked inconsistent."""
    fields: list[tuple[str, str]] = []
    suspicious = False
    position = 0
    while position < len(body):
        if body[position] == GS:
            position += 1
            continue
        ai = _match_ai(body, position)
        if ai is None:
            fields.append(("?", body[position:]))
            break
        position += len(ai)
        fixed = GS1_FIXED.get(ai) or GS1_FIXED_4.get(ai)
        if fixed:
            fields.append((ai, body[position : position + fixed]))
            position += fixed
            continue
        end = body.find(GS, position)
        end = len(body) if end == -1 else end
        value = body[position:end]
        if len(value) > GS1_VARIABLE[ai]:
            suspicious = True
        fields.append((ai, value))
        position = end
    return fields, suspicious


def _parse_gs1(body: str, today: date, lang: str) -> PackageScan:
    scan = PackageScan(format="gs1")
    if body.startswith("]d2") or body.startswith("]C1") or body.startswith("]Q3"):
        body = body[3:]
    body = body.strip(GS)
    if "(" in body:
        fields = [(m.group(1), m.group(2)) for m in re.finditer(r"\((\d{2,4})\)([^()]*)", body)]
        suspicious = False
    else:
        fields, suspicious = _gs1_fields(body)
    for ai, value in fields:
        if ai == "01":
            scan.gtin = value
            _check(scan, "gtin_check_digit", "ok" if is_valid_gtin(value) else "fail", lang)
            scan.pzn = scan.pzn or pzn_from_gtin(value)
        elif ai == "17":
            _set_expiry(scan, value, today, lang)
        elif ai == "10":
            scan.batch = value
        elif ai == "21":
            scan.serial = value
        elif ai == "710":
            scan.nhrn = value
            candidate = normalize_pzn(value)
            if candidate and scan.pzn is None:
                scan.pzn = candidate
        elif ai == "11":
            try:
                scan.production_date, _ = parse_yymmdd(value, today)
            except ExpiryError:
                scan.unknown_fields.append("11")
        else:
            scan.unknown_fields.append(ai)
    _check_pzn(scan, lang)
    if suspicious:
        _check(scan, "separators", "warn", lang)
    if scan.gtin is None:
        _check(scan, "product_code", "fail", lang)
    return scan


def _looks_like_gs1(text: str) -> bool:
    if text.startswith(("]d2", "]C1", "]Q3", "(01)", GS + "01")):
        return True
    return bool(re.match(r"^01\d{14}", text)) and len(text) > 16


def parse_package_code(raw: str, today: date, lang: str = "de") -> PackageScan:
    """Parse any supported package code. Never raises for bad input: ``format="unknown"`` + checks."""
    text = normalize_separators(raw or "").strip()
    if text.startswith(IFA_HEADER):
        return _parse_ifa(text[len(IFA_HEADER) :], today, lang)
    if text.startswith(ISO_FORMAT_05):
        return _parse_gs1(text[len(ISO_FORMAT_05) :].split(RS)[0], today, lang)
    if _looks_like_gs1(text):
        return _parse_gs1(text, today, lang)
    compact = text.replace(" ", "")
    if re.fullmatch(r"(?i)(?:PZN)?[:#]?-\d{7,8}", compact) or re.fullmatch(r"\d{7}", compact):
        scan = PackageScan(format="code39", pzn=normalize_pzn(compact))
        _check_pzn(scan, lang)
        return scan
    if re.fullmatch(r"\d{8}", compact) and is_valid_pzn(compact):
        # 8 digits: PZN (Code 39 without dash) if the check digit fits, else EAN-8 below
        scan = PackageScan(format="code39", pzn=compact)
        _check_pzn(scan, lang)
        return scan
    if re.fullmatch(r"\d{8}|\d{12,14}", compact):
        scan = PackageScan(format="ean", gtin=compact)
        _check(scan, "gtin_check_digit", "ok" if is_valid_gtin(compact) else "fail", lang)
        scan.pzn = pzn_from_gtin(compact)
        _check_pzn(scan, lang)
        return scan
    scan = PackageScan(format="unknown")
    _check(scan, "format", "fail", lang)
    return scan
