"""PZN/PPN/GTIN check digits and the package code parser (IFA, GS1, Code 39, NTIN). Synthetic codes only."""

from __future__ import annotations

from datetime import date

import pytest

from app.modules.medcommon.barcodes import GS, RS, parse_package_code
from app.modules.medcommon.codes import (
    gtin_check_digit,
    is_valid_gtin,
    is_valid_ppn,
    is_valid_pzn,
    normalize_pzn,
    ntin_for_pzn,
    ppn_check_digits,
    ppn_for_pzn,
    pzn_check_digit,
    pzn_from_gtin,
    pzn_from_ppn,
)

TODAY = date(2026, 12, 3)
PZN = "01234562"  # 0*1+1*2+2*3+3*4+4*5+5*6+6*7 = 112, 112 % 11 = 2
PPN = "110123456224"  # hand-computed: sum(ord(c) * w, w = 2..11) = 3322, 3322 % 97 = 24
NTIN = "04150012345623"  # GS1 mod 10 over 0415001234562 -> 3


def ifa(*fields: str) -> str:
    return "[)>" + RS + "06" + GS + GS.join(fields) + RS + "\x04"


# --- check digits ------------------------------------------------------------------------------------


def test_pzn_check_digit_known_vector() -> None:
    assert pzn_check_digit("0123456") == 2
    assert is_valid_pzn(PZN)
    assert not is_valid_pzn("01234563")
    assert not is_valid_pzn("1234562")  # 7 digits must be normalised first
    assert not is_valid_pzn(None)


def test_pzn_remainder_ten_is_never_valid() -> None:
    assert pzn_check_digit("0000003") is None  # 3 * 7 = 21, 21 % 11 = 10
    assert not any(is_valid_pzn(f"0000003{d}") for d in range(10))


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("01234562", PZN),
        ("1234562", PZN),  # old PZN7 -> leading zero, same check digit
        ("-01234562", PZN),
        ("PZN - 1234562", PZN),
        ("PZN-01234562", PZN),
        ("pzn: 01234562", PZN),
        ("12345", None),
        ("ABCDEFGH", None),
        (None, None),
    ],
)
def test_normalize_pzn(raw: str | None, expected: str | None) -> None:
    assert normalize_pzn(raw) == expected


def test_ppn_check_digits_and_conversion() -> None:
    assert ppn_check_digits("1101234562") == "24"
    assert ppn_for_pzn(PZN) == PPN
    assert is_valid_ppn(PPN)
    assert not is_valid_ppn("110123456225")
    assert pzn_from_ppn(PPN) == PZN
    assert pzn_from_ppn("120123456200") is None  # other PRA code


def test_gtin_and_ntin() -> None:
    assert gtin_check_digit("0415001234562") == 3
    assert ntin_for_pzn(PZN) == NTIN
    assert is_valid_gtin(NTIN)
    assert is_valid_gtin("4006381333931")  # EAN-13 example from the GS1 check digit calculator docs
    assert not is_valid_gtin("04150012345624")
    assert pzn_from_gtin(NTIN) == PZN
    assert pzn_from_gtin(NTIN[1:]) == PZN  # as EAN-13 without leading zero
    assert pzn_from_gtin("04006381333931") is None


# --- IFA ---------------------------------------------------------------------------------------------


def test_ifa_datamatrix_full() -> None:
    scan = parse_package_code(ifa(f"9N{PPN}", "1TCH-4711", "D270331", "SSER123456789"), TODAY)
    assert scan.format == "ifa"
    assert (scan.ppn, scan.pzn, scan.batch, scan.serial) == (PPN, PZN, "CH-4711", "SER123456789")
    assert scan.expiry == date(2027, 3, 31) and scan.expiry_precision == "day"
    assert scan.ok
    assert {c.rule for c in scan.checks} >= {"ppn_check_digit", "pzn_check_digit", "expiry_valid"}


def test_ifa_month_only_expiry_and_free_field_order() -> None:
    scan = parse_package_code(ifa("SABC", "D280200", "1TL1", f"9N{PPN}"), TODAY)
    assert scan.expiry == date(2028, 2, 29)  # DD=00 -> last day of the month (leap year)
    assert scan.expiry_precision == "month"
    assert scan.serial == "ABC" and scan.batch == "L1"


def test_ifa_with_visible_separators() -> None:
    raw = f"[)><RS>06<GS>9N{PPN}<GS>1TB7<GS>D270900<GS>SXYZ<RS><EOT>"
    scan = parse_package_code(raw, TODAY)
    assert scan.format == "ifa" and scan.pzn == PZN and scan.expiry == date(2027, 9, 30)
    scan2 = parse_package_code(f"[)>␞06␝9N{PPN}␝1TB7␝D270915␞␄", TODAY)
    assert scan2.expiry == date(2027, 9, 15) and scan2.batch == "B7"


def test_ifa_bad_ppn_and_bad_date() -> None:
    scan = parse_package_code(ifa("9N110123456225", "1TB", "D271340", "S1"), TODAY)
    status = {c.rule: c.status for c in scan.checks}
    assert status["ppn_check_digit"] == "fail"
    assert status["expiry_valid"] == "fail"
    assert scan.expiry is None and not scan.ok


def test_ifa_without_product_code_fails() -> None:
    scan = parse_package_code(ifa("1TB", "D270101"), TODAY)
    assert any(c.rule == "product_code" and c.status == "fail" for c in scan.checks)


# --- GS1 ---------------------------------------------------------------------------------------------


def test_gs1_element_string_with_fnc1() -> None:
    raw = f"01{NTIN}17270400" + "10LOT-9" + GS + "21SN0001" + GS + f"710{PZN}"
    scan = parse_package_code(raw, TODAY)
    assert scan.format == "gs1"
    assert scan.gtin == NTIN and scan.pzn == PZN and scan.nhrn == PZN
    assert scan.expiry == date(2027, 4, 30) and scan.expiry_precision == "month"
    assert scan.batch == "LOT-9" and scan.serial == "SN0001"
    assert scan.ok


def test_gs1_symbology_prefix_and_leading_fnc1() -> None:
    scan = parse_package_code(f"]d201{NTIN}21ABC{GS}17261231{GS}10X1", TODAY)
    assert scan.serial == "ABC" and scan.expiry == date(2026, 12, 31) and scan.batch == "X1"
    scan2 = parse_package_code(f"{GS}01{NTIN}17261231", TODAY)
    assert scan2.format == "gs1" and scan2.pzn == PZN


def test_gs1_human_readable_parentheses() -> None:
    scan = parse_package_code(f"(01){NTIN}(17)270331(10)AB12(21)XYZ", TODAY)
    assert scan.format == "gs1" and scan.batch == "AB12" and scan.serial == "XYZ"
    assert scan.expiry == date(2027, 3, 31)


def test_gs1_wrong_gtin_check_digit() -> None:
    scan = parse_package_code("0104150012345624" + "17270331", TODAY)
    assert any(c.rule == "gtin_check_digit" and c.status == "fail" for c in scan.checks)


def test_gs1_non_pzn_gtin_has_no_pzn() -> None:
    scan = parse_package_code("0104006381333931" + "17270331", TODAY)
    assert scan.pzn is None and scan.gtin == "04006381333931"


# --- Code 39 / EAN -----------------------------------------------------------------------------------


@pytest.mark.parametrize("raw", ["-01234562", "-1234562", "PZN-01234562", "PZN - 1234562", "01234562"])
def test_code39_pzn(raw: str) -> None:
    scan = parse_package_code(raw, TODAY)
    assert scan.format == "code39" and scan.pzn == PZN and scan.ok
    assert scan.expiry is None  # OTC codes carry no expiry


def test_code39_wrong_check_digit() -> None:
    scan = parse_package_code("-01234563", TODAY)
    assert scan.format == "code39"
    assert any(c.rule == "pzn_check_digit" and c.status == "fail" for c in scan.checks)


def test_ean13_ntin_without_leading_zero() -> None:
    scan = parse_package_code(NTIN[1:], TODAY)
    assert scan.format == "ean" and scan.pzn == PZN and scan.ok


def test_unknown_format() -> None:
    scan = parse_package_code("hello world", TODAY)
    assert scan.format == "unknown" and not scan.ok
    assert scan.checks[0].message  # localised text, never the raw value


def test_messages_are_localised() -> None:
    de = parse_package_code("-01234563", TODAY, "de").checks[0].message
    en = parse_package_code("-01234563", TODAY, "en").checks[0].message
    assert "Prüfziffer" in de and "check digit" in en
