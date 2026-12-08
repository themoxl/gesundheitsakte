"""BMP XML parser: single page, Latin-1 bytes, multi-page combining, errors, XML attacks (synthetic XML)."""

from __future__ import annotations

from datetime import date, datetime

import pytest

from app.modules.medications.bmp import BmpError, combine_pages, decode_payload
from app.modules.medications.capture import payload_from_plan
from app.modules.medications.tests.bmp_samples import (
    INSTANCE,
    PZN_A,
    PZN_B,
    PZN_C,
    latin1_b64,
    multi_page,
    single_page,
)


def test_single_page_structure() -> None:
    plan = combine_pages([single_page()])
    assert plan.instance_id == INSTANCE and plan.version == "028"
    assert plan.complete and plan.page_count == 1 and plan.pages_missing == []
    assert plan.patient.family_name == "Beispiel" and plan.patient.birth_date == date(1981, 9, 2)
    assert plan.author.name == "Hausarztpraxis Müller-Lüdenscheidt"
    assert plan.author.printed_at == datetime(2026, 11, 20, 9, 30)
    assert plan.parameters is not None and plan.parameters.allergies == "Pflasterallergie (laut Plan)"
    assert [s.title for s in plan.sections] == [None, "Wöchentliche Anwendung", "Bedarfsmedikation"]
    meds = plan.medications
    assert len(meds) == 5
    first = meds[0]
    assert first.name == "Testpril Beispiel" and first.form == "Tabletten" and first.form_code == "TAB"
    assert first.ingredients[0].name == "Testpril" and first.ingredients[0].strength == "5 mg"
    assert (first.morning, first.midday, first.evening, first.night) == ("1", None, None, None)
    assert first.unit == "Stück" and first.instructions == "zum Frühstück" and first.reason == "Blutdruck"
    assert meds[1].pzn == PZN_A and meds[1].pzn_valid and meds[1].name is None
    assert meds[2].pzn == PZN_B and meds[2].unit == "IE"
    assert meds[3].pzn == PZN_C and meds[3].weekday == 1
    assert meds[4].as_needed and meds[4].dosage_text == "max. 3x täglich"
    texts = [i for s in plan.sections for i in s.items if i.kind == "text"]
    assert texts[0].text == "Bitte Plan zu jedem Termin mitbringen"


def test_latin1_bytes_decode_umlauts() -> None:
    xml = decode_payload(data_base64=latin1_b64(single_page()))
    plan = combine_pages([xml])
    assert plan.author.name == "Hausarztpraxis Müller-Lüdenscheidt"
    assert plan.medications[0].instructions == "zum Frühstück"


def test_text_input_with_declaration_and_bom() -> None:
    plan = combine_pages([chr(0xFEFF) + single_page()])
    assert plan.complete


def test_multi_page_in_any_order_and_duplicate_scans() -> None:
    plan = combine_pages([multi_page(2), multi_page(1), multi_page(2)])
    assert plan.complete and plan.page_count == 2 and plan.pages_scanned == [1, 2]
    names = [m.name for m in plan.medications]
    assert names == ["Erstmittel Beispiel", "Zweitmittel Beispiel", "Magnesium Beispiel"]
    # section 412 continues from page 1 to page 2 -> merged into one section
    assert [s.code for s in plan.sections] == ["412", "418"]
    assert plan.medications[2].unit == "Brausetablette"
    assert plan.medications[1].page == 2


def test_multi_page_missing_page() -> None:
    plan = combine_pages([multi_page(1, total=3), multi_page(3, total=3)])
    assert not plan.complete and plan.pages_missing == [2]
    payload = payload_from_plan(plan)
    assert payload.pages_missing == [2]


@pytest.mark.parametrize(
    ("pages", "code"),
    [
        ([multi_page(1), multi_page(2, instance="FFFF0000FFFF0000FFFF0000FFFF0000")], "bmp_mixed_plans"),
        ([multi_page(1, total=2), multi_page(3, total=3)], "bmp_page_count_mismatch"),
        (["<MP v='028' U='X' a='3' z='2'/>"], "bmp_bad_page"),
        (["<MX v='028' U='X'/>"], "bmp_wrong_root"),
        (["<MP v='028'>"], "bmp_malformed"),
        (["<MP v='028'/>"], "bmp_missing_id"),
        (["just text"], "bmp_not_xml"),
    ],
)
def test_errors(pages: list[str], code: str) -> None:
    with pytest.raises(BmpError) as info:
        combine_pages(pages)
    assert info.value.code == code


def test_entity_expansion_is_rejected() -> None:
    attack = (
        '<?xml version="1.0"?><!DOCTYPE MP [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;">]>'
        '<MP v="028" U="X"><P g="&b;" f="x" b="20000101"/><A n="x" t="20260101"/></MP>'
    )
    with pytest.raises(BmpError) as info:
        combine_pages([attack])
    assert info.value.code == "bmp_malformed"


def test_unknown_version_is_a_warning() -> None:
    plan = combine_pages(['<MP v="099" U="ABC"><P g="A" f="B" b="20000101"/><A n="X" t="20260101"/></MP>'])
    assert "unknown_version:099" in plan.warnings
    assert plan.author.printed_at == datetime(2026, 1, 1)


def test_empty_input() -> None:
    with pytest.raises(BmpError):
        decode_payload(text="  ")
    with pytest.raises(BmpError):
        decode_payload(data_base64="not base64!!")


def test_payload_from_plan_keeps_lines_and_notes() -> None:
    payload = payload_from_plan(combine_pages([single_page()]))
    assert payload.instance_id == INSTANCE and payload.printed_at == datetime(2026, 11, 20, 9, 30)
    assert len(payload.items) == 5 and payload.items[0].name_source == "plan"
    assert payload.items[0].strength == "5 mg"
    assert payload.items[4].as_needed
    assert payload.notes == ["Bedarfsmedikation – Bitte Plan zu jedem Termin mitbringen"]
    assert payload.allergies_text == "Pflasterallergie (laut Plan)"
    assert payload.patient_birth_date == date(1981, 9, 2)
