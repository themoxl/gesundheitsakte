"""Parser for the Bundeseinheitlicher Medikationsplan (BMP) barcode, KBV "Anlage 3" (v2.8, also v2.7/2.6).

One DataMatrix per page carries an ISO-8859-1 XML document (≤ 1,400 bytes)::

    <MP v="028" U="<instance id>" l="de-DE" a="1" z="2">     a = page, z = page count (multi-page plans)
      <P g="given" f="family" b="YYYYMMDD" s="W"/>           patient (the insurance number is never kept)
      <A n="issuer" t="2026-07-01T12:00:00" .../>            issuer + print timestamp
      <O ai="allergies as text" w="weight" .../>             optional parameters
      <S c="411"> | <S t="free title">                       section (code or free title)
        <M p="PZN" a="name" f="IFA form" fd="form text" m="1" d="0" v="1" h="0" t="free dosage"
           du="unit code" dud="unit text" wo="weekday" i="hints" r="reason" x="extra line">
          <W w="ingredient" s="strength"/>
        </M>
        <X t="free text line"/>   <R t="recipe" x="..."/>
      </S>
    </MP>

Pages of one plan share ``U`` and are combined in page order; missing pages are reported so the scanner can
ask for them. XML is parsed with defusedxml. Nothing here is logged.
"""

from __future__ import annotations

import base64
import binascii
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal
from xml.etree.ElementTree import Element

from defusedxml import ElementTree as SafeET
from pydantic import Field

from app.modules.medcommon.codes import is_valid_pzn, normalize_pzn
from app.modules.medcommon.units import IFA_FORMS, bmp_unit_text
from app.schemas import ApiModel

SUPPORTED_VERSIONS = ("026", "027", "028")
AS_NEEDED_SECTION = "411"

# KBV Anlage 3, "Zwischenüberschriften" (attribute S/@c)
SECTION_TITLES: dict[str, str] = {
    "411": "Bedarfsmedikation",
    "412": "Dauermedikation",
    "413": "Intramuskuläre Anwendung",
    "414": "Besondere Anwendung",
    "415": "Intravenöse Anwendung",
    "416": "Anwendung unter die Haut",
    "417": "Fertigspritze",
    "418": "Selbstmedikation",
    "419": "Allergiehinweise",
    "421": "Wichtige Hinweise",
    "422": "Wichtige Angaben",
    "423": "zu besonderen Zeiten anzuwendende Medikamente",
    "424": "zeitlich befristet anzuwendende Medikamente",
    "425": "Wöchentliche Anwendung",
}
WEEKDAYS = ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag")


class BmpError(ValueError):
    """Input is not a (supported) BMP. ``code`` is a stable API error code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class BmpIngredient(ApiModel):
    name: str
    strength: str | None = None


class BmpItem(ApiModel):
    """One line of the plan: ``kind="medication"`` (``M``), ``"text"`` (``X``) or ``"recipe"`` (``R``)."""

    kind: Literal["medication", "text", "recipe"]
    page: int
    section_code: str | None = None
    section_title: str | None = None
    pzn: str | None = None
    pzn_valid: bool | None = None
    name: str | None = None
    form_code: str | None = None
    form: str | None = None
    ingredients: list[BmpIngredient] = Field(default_factory=list)
    morning: str | None = None
    midday: str | None = None
    evening: str | None = None
    night: str | None = None
    dosage_text: str | None = None
    weekday: int | None = None
    unit_code: str | None = None
    unit: str | None = None
    instructions: str | None = None
    reason: str | None = None
    note: str | None = None
    text: str | None = None
    as_needed: bool = False


class BmpSection(ApiModel):
    code: str | None = None
    title: str | None = None
    items: list[BmpItem] = Field(default_factory=list)


class BmpPatient(ApiModel):
    given_name: str | None = None
    family_name: str | None = None
    birth_date: date | None = None
    sex: str | None = None


class BmpAuthor(ApiModel):
    name: str | None = None
    street: str | None = None
    postal_code: str | None = None
    city: str | None = None
    phone: str | None = None
    email: str | None = None
    printed_at: datetime | None = None


class BmpParameters(ApiModel):
    allergies: str | None = None
    pregnant: bool | None = None
    breastfeeding: bool | None = None
    weight_kg: str | None = None
    height_cm: str | None = None
    creatinine: str | None = None
    text: str | None = None


class BmpPlan(ApiModel):
    instance_id: str
    version: str
    language: str | None = None
    page_count: int
    pages_scanned: list[int]
    pages_missing: list[int]
    complete: bool
    patient: BmpPatient
    author: BmpAuthor
    parameters: BmpParameters | None = None
    sections: list[BmpSection]
    warnings: list[str] = Field(default_factory=list)

    @property
    def medications(self) -> list[BmpItem]:
        return [item for section in self.sections for item in section.items if item.kind == "medication"]


@dataclass
class _Page:
    instance_id: str
    version: str
    language: str | None
    number: int
    count: int
    root: Element
    warnings: list[str]


def decode_payload(text: str | None = None, data_base64: str | None = None) -> str:
    """Scanner output -> XML text. Raw bytes are ISO-8859-1 (plan.md §10); text is used as decoded."""
    if data_base64:
        try:
            raw = base64.b64decode(data_base64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise BmpError("bmp_invalid_input", "data is not valid base64") from exc
        return raw.decode("latin-1")
    if text is None or not text.strip():
        raise BmpError("bmp_invalid_input", "empty code")
    return text


def _strip(xml: str) -> str:
    value = xml.replace(chr(0xFEFF), "").strip()
    return re.sub(r"^<\?xml[^?]*\?>\s*", "", value, flags=re.IGNORECASE)


def _attr(element: Element | None, name: str) -> str | None:
    if element is None:
        return None
    value = element.get(name)
    if value is None:
        return None
    value = value.strip()
    return value or None


def _int(value: str | None, default: int) -> int:
    try:
        return int(value) if value is not None else default
    except ValueError:
        return default


def _yyyymmdd(value: str | None) -> date | None:
    if not value or not re.fullmatch(r"\d{8}", value):
        return None
    try:
        return date(int(value[:4]), int(value[4:6]), int(value[6:]))
    except ValueError:
        return None  # BMP allows "00" for unknown month/day in birth dates


def _timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y%m%d%H%M%S", "%Y%m%d", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def parse_page(xml_text: str) -> _Page:
    text = _strip(xml_text)
    if not text.startswith("<"):
        raise BmpError("bmp_not_xml", "code does not contain XML")
    try:
        root = SafeET.fromstring(text)
    except Exception as exc:  # defusedxml raises ParseError or its own DTD/entity errors
        raise BmpError("bmp_malformed", "BMP XML could not be parsed") from exc
    if root.tag != "MP":
        raise BmpError("bmp_wrong_root", "root element is not <MP>")
    instance_id, version = _attr(root, "U"), _attr(root, "v")
    if not instance_id or not version:
        raise BmpError("bmp_missing_id", "BMP without instance id or version")
    warnings: list[str] = []
    if version not in SUPPORTED_VERSIONS:
        warnings.append(f"unknown_version:{version}")
    count = max(1, _int(_attr(root, "z"), 1))
    number = _int(_attr(root, "a"), 1)
    if number < 1 or number > count:
        raise BmpError("bmp_bad_page", "page number outside the page count")
    return _Page(instance_id, version, _attr(root, "l"), number, count, root, warnings)


def _section_items(section: Element, page: int, code: str | None, title: str | None) -> list[BmpItem]:
    items: list[BmpItem] = []
    for child in section:
        if child.tag == "M":
            raw_pzn = _attr(child, "p")
            pzn = normalize_pzn(raw_pzn) if raw_pzn else None
            form_code = _attr(child, "f")
            unit_code = _attr(child, "du")
            weekday = _int(_attr(child, "wo"), 0) or None
            dosage_text = _attr(child, "t")
            items.append(
                BmpItem(
                    kind="medication",
                    page=page,
                    section_code=code,
                    section_title=title,
                    pzn=pzn or raw_pzn,
                    pzn_valid=is_valid_pzn(pzn) if raw_pzn else None,
                    name=_attr(child, "a"),
                    form_code=form_code,
                    form=_attr(child, "fd") or (IFA_FORMS.get(form_code.upper(), form_code) if form_code else None),
                    ingredients=[
                        BmpIngredient(name=w, strength=_attr(ingredient, "s"))
                        for ingredient in child
                        if ingredient.tag == "W" and (w := _attr(ingredient, "w"))
                    ],
                    morning=_attr(child, "m"),
                    midday=_attr(child, "d"),
                    evening=_attr(child, "v"),
                    night=_attr(child, "h"),
                    dosage_text=dosage_text,
                    weekday=weekday if weekday and 1 <= weekday <= 7 else None,
                    unit_code=unit_code,
                    unit=_attr(child, "dud") or bmp_unit_text(unit_code),
                    instructions=_attr(child, "i"),
                    reason=_attr(child, "r"),
                    note=_attr(child, "x"),
                    as_needed=code == AS_NEEDED_SECTION,
                )
            )
        elif child.tag in ("X", "R"):
            text = _attr(child, "t")
            if text:
                items.append(
                    BmpItem(
                        kind="text" if child.tag == "X" else "recipe",
                        page=page,
                        section_code=code,
                        section_title=title,
                        text=text,
                        note=_attr(child, "x"),
                    )
                )
    return items


def combine_pages(xml_pages: Iterable[str]) -> BmpPlan:
    """Parse one or more scanned pages of the same plan. Raises :class:`BmpError` for unusable input."""
    pages = [parse_page(xml) for xml in xml_pages]
    if not pages:
        raise BmpError("bmp_invalid_input", "no code given")
    first = pages[0]
    if any(p.instance_id != first.instance_id for p in pages):
        raise BmpError("bmp_mixed_plans", "codes belong to different plans")
    if any(p.count != first.count for p in pages):
        raise BmpError("bmp_page_count_mismatch", "pages declare different page counts")
    by_number: dict[int, _Page] = {}
    for page in pages:
        by_number.setdefault(page.number, page)  # the same page scanned twice is harmless
    ordered = [by_number[n] for n in sorted(by_number)]
    missing = [n for n in range(1, first.count + 1) if n not in by_number]
    root = ordered[0].root
    patient_el = root.find("P")
    author_el = root.find("A")
    params_el = root.find("O")
    sections: list[BmpSection] = []
    for page in ordered:
        for section_el in page.root.findall("S"):
            code = _attr(section_el, "c")
            title = _attr(section_el, "t") or (SECTION_TITLES.get(code, f"Abschnitt {code}") if code else None)
            items = _section_items(section_el, page.number, code, title)
            if sections and sections[-1].code == code and sections[-1].title == title:
                sections[-1].items.extend(items)  # a section continued on the next page
            else:
                sections.append(BmpSection(code=code, title=title, items=items))
    parameters = None
    if params_el is not None:
        parameters = BmpParameters(
            allergies=_attr(params_el, "ai"),
            pregnant=True if _attr(params_el, "p") == "1" else None,
            breastfeeding=True if _attr(params_el, "b") == "1" else None,
            weight_kg=_attr(params_el, "w"),
            height_cm=_attr(params_el, "h"),
            creatinine=_attr(params_el, "c"),
            text=_attr(params_el, "x"),
        )
    warnings = sorted({w for page in ordered for w in page.warnings})
    if patient_el is None or author_el is None:
        warnings.append("missing_patient_or_issuer")
    return BmpPlan(
        instance_id=first.instance_id,
        version=first.version,
        language=first.language,
        page_count=first.count,
        pages_scanned=sorted(by_number),
        pages_missing=missing,
        complete=not missing,
        patient=BmpPatient(
            given_name=_attr(patient_el, "g"),
            family_name=_attr(patient_el, "f"),
            birth_date=_yyyymmdd(_attr(patient_el, "b")),
            sex=_attr(patient_el, "s"),
        ),
        author=BmpAuthor(
            name=_attr(author_el, "n"),
            street=_attr(author_el, "s"),
            postal_code=_attr(author_el, "z"),
            city=_attr(author_el, "c"),
            phone=_attr(author_el, "p"),
            email=_attr(author_el, "e"),
            printed_at=_timestamp(_attr(author_el, "t")),
        ),
        parameters=parameters,
        sections=sections,
        warnings=warnings,
    )
