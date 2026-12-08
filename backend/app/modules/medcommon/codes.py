"""Check digits and conversions for German pharmaceutical identifiers.

* **PZN** (Pharmazentralnummer, 8 digits; old 7-digit PZNs get a leading ``0``): the last digit is a
  modulo-11 check digit over the first 7 digits with weights 1..7. A remainder of 10 means the number is
  never issued (invalid). The weights of the 7-digit PZN (2..7 over 6 digits) give the same check digit after
  prefixing ``0``. Source: IFA "Technische Hinweise Code 39" / PZN-Prüfziffernverfahren.
* **PPN** (Pharmacy Product Number, IFA): ``11`` (PRA code for PZN) + PZN8 + two check digits. The check
  digits are the sum of ``ord(char) * weight`` (weights from 2, ascending, left to right) modulo 97, zero
  padded. Source: IFA-Spezifikation PPN-Code Handelspackung.
* **NTIN** (GS1 GTIN-14 for PZN-coded packs): ``04150`` + PZN8 + GS1 modulo-10 check digit.
"""

from __future__ import annotations

import re

PZN_PREFIX_NTIN = "04150"
PRA_PZN = "11"
_DIGITS8 = re.compile(r"^\d{8}$")
_PZN_TEXT = re.compile(r"^\s*(?:PZN)?\s*[:#]?\s*-?\s*(\d{7,8})\s*$", re.IGNORECASE)


def pzn_check_digit(first7: str) -> int | None:
    """Check digit for the first 7 digits of a PZN8, ``None`` if the remainder is 10 (never issued)."""
    if len(first7) != 7 or not first7.isdigit():
        raise ValueError("expected 7 digits")
    remainder = sum(int(digit) * weight for weight, digit in enumerate(first7, start=1)) % 11
    return None if remainder == 10 else remainder


def is_valid_pzn(pzn: str | None) -> bool:
    """True for an 8-digit PZN with a correct check digit."""
    if not pzn or not _DIGITS8.match(pzn):
        return False
    check = pzn_check_digit(pzn[:7])
    return check is not None and check == int(pzn[7])


def normalize_pzn(value: str | None) -> str | None:
    """``"PZN - 1234567"`` / ``"-01234562"`` / ``"01234562"`` -> ``"01234562"`` (8 digits) or ``None``.

    Only the format is normalised; use :func:`is_valid_pzn` for the check digit.
    """
    if value is None:
        return None
    match = _PZN_TEXT.match(str(value))
    if not match:
        return None
    digits = match.group(1)
    return digits.zfill(8)


def ppn_check_digits(base: str) -> str:
    """Two check digits for the first 10 characters of a PPN (``"11" + PZN8``)."""
    if len(base) != 10 or not base.isalnum():
        raise ValueError("expected 10 alphanumeric characters")
    total = sum(ord(char) * weight for weight, char in enumerate(base.upper(), start=2))
    return f"{total % 97:02d}"


def is_valid_ppn(ppn: str | None) -> bool:
    if not ppn or len(ppn) != 12 or not ppn[:10].isalnum() or not ppn[10:].isdigit():
        return False
    return ppn_check_digits(ppn[:10]) == ppn[10:]


def ppn_for_pzn(pzn: str) -> str:
    base = PRA_PZN + pzn
    return base + ppn_check_digits(base)


def pzn_from_ppn(ppn: str | None) -> str | None:
    """PZN contained in a PPN with PRA code ``11`` (format only, no check-digit validation)."""
    if ppn and len(ppn) == 12 and ppn.startswith(PRA_PZN) and ppn[2:10].isdigit():
        return ppn[2:10]
    return None


def gtin_check_digit(body: str) -> int:
    """GS1 modulo-10 check digit for the digits *without* the check digit (any GTIN length)."""
    if not body.isdigit():
        raise ValueError("expected digits")
    total = sum(int(digit) * (3 if index % 2 == 0 else 1) for index, digit in enumerate(reversed(body)))
    return (10 - total % 10) % 10


def is_valid_gtin(gtin: str | None) -> bool:
    if not gtin or not gtin.isdigit() or len(gtin) not in (8, 12, 13, 14):
        return False
    return gtin_check_digit(gtin[:-1]) == int(gtin[-1])


def ntin_for_pzn(pzn: str) -> str:
    body = PZN_PREFIX_NTIN + pzn
    return body + str(gtin_check_digit(body))


def pzn_from_gtin(gtin: str | None) -> str | None:
    """PZN of a PZN-based NTIN (``04150`` + PZN8 + check, also as 13-digit EAN ``4150…``)."""
    if not gtin or not gtin.isdigit():
        return None
    padded = gtin.zfill(14)
    if len(padded) == 14 and padded.startswith(PZN_PREFIX_NTIN):
        return padded[5:13]
    return None
