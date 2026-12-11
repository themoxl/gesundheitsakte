"""Capture schema ``procedures.hearing``: hearing and balance measurements read from a printout or its photo.

Numbers printed on the page are taken over as printed (pure-tone audiogram table, TEOAE, the caloric table with its
rows SPN, the irrigation runs, "SD %" and "RU"). The one exception to "only printed numbers": an audiogram printed
only as a chart (symbols on a grid) is read from the page image, symbol by symbol, and each such threshold carries
``from_chart`` so the review asks the person to compare it with the photo. A printed number always wins over a value
read from the chart; without a page image nothing is read from a chart. No other curve or diagram is read, nothing
is estimated, interpolated or computed.
``apply`` merges the confirmed values into the examination that has the source document linked as its report, so
several photos of one examination add up; without such an examination it creates one. Nothing is evaluated.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.capture.contract import CaptureCheck, CaptureContext, CaptureSchema
from app.core.documents.models import Document
from app.core.links.models import Link
from app.errors import bad_request
from app.i18n import translator
from app.modules.procedures import service
from app.modules.procedures.capture import parse_german_date
from app.modules.procedures.models import Procedure
from app.modules.procedures.schemas import HearingCaloricSummary, HearingMeasurements
from app.schemas import EntityRef

t = translator(__package__)

Ear = Literal["right", "left"]
_EARS = {"r": "right", "re": "right", "rechts": "right", "right": "right", "l": "left", "li": "left", "links": "left"}
_EARS["left"] = "left"
_CONDUCTIONS = {"air": "air", "luft": "air", "luftleitung": "air", "ll": "air", "ac": "air"}
_CONDUCTIONS.update({"bone": "bone", "knochen": "bone", "knochenleitung": "bone", "kl": "bone", "bc": "bone"})
_MEDIA = {"lu": "air", "luft": "air", "air": "air", "luftspülung": "air", "luftkalorik": "air"}
_MEDIA.update({"wa": "water", "wasser": "water", "water": "water", "wasserspülung": "water", "wasserkalorik": "water"})
# "Spontannystagmus: nicht berücksichtigt" -> False; the negation is looked for first
_NOT_CONSIDERED = re.compile(r"\b(?:nicht|not|nein|no|kein|keine)\b|unber(?:ü|ue|u)cksichtigt")
_CONSIDERED = re.compile(r"ber(?:ü|ue|u)cksichtigt|considered|\bja\b|\byes\b")
AUDIOGRAM_RANGE = (-30.0, 150.0)
FREQUENCY_RANGE = (20, 20_000)
SUMMARY_ROWS = ("spontaneous", "side_difference", "directional_preponderance")


def _word(value: Any, words: dict[str, str]) -> Any:
    if isinstance(value, str):
        return words.get(re.sub(r"[^a-zäöü]", "", value.casefold()), value)
    return value


def _number(value: Any) -> Any:
    """``"-2,5"`` / ``"−10"`` / ``"25 dB"`` -> float; anything else is left for validation to reject."""
    if isinstance(value, str):
        text = value.strip().replace("−", "-").replace(",", ".")
        match = re.fullmatch(r"([-+]?\d+(?:\.\d+)?)\s*[^\d]*", text)
        return float(match.group(1)) if match else value
    return value


def _integer(value: Any) -> Any:
    """``"-12"`` / ``"12 Schläge"`` / ``12.0`` -> 12; a fraction stays for validation to reject (nothing is rounded)."""
    value = _number(value)
    return int(value) if isinstance(value, float) and value.is_integer() else value


def _considered(value: Any) -> Any:
    """``"berücksichtigt"`` -> True, ``"Nicht berücksichtigt"`` -> False; booleans and "true"/"false" as usual."""
    if isinstance(value, str):
        text = value.casefold()
        if _NOT_CONSIDERED.search(text):
            return False
        if _CONSIDERED.search(text):
            return True
    return value


def _filled(value: BaseModel | None, *ignore: str) -> bool:
    """At least one field (apart from ``ignore``) holds a value."""
    if value is None:
        return False
    return any(getattr(value, name) is not None for name in type(value).model_fields if name not in ignore)


class _EarValue(BaseModel):
    ear: Ear = Field(description="'right' or 'left' as labelled on the printout (R/rechts, L/links)")

    _e = field_validator("ear", mode="before")(lambda v: _word(v, _EARS))


class HearingAudiogramValue(_EarValue):
    conduction: Literal["air", "bone"] = Field(description="'air' (Luftleitung) or 'bone' (Knochenleitung)")
    frequency_hz: int = Field(
        description="Frequency in Hz as printed or as labelled on the chart's frequency axis, e.g. 1000 for '1 kHz'"
    )
    db_hl: float = Field(
        description="Threshold in dB HL as printed (may be negative); read off the chart only if no number is printed"
    )
    # Left out of the stored payload while false, so payloads of printed tables stay as they were.
    from_chart: bool = Field(
        default=False,
        exclude_if=lambda value: not value,
        description="true only if this threshold is not printed as a number but read off a symbol on the audiogram "
        "chart (dB HL rounded to the nearest 5 dB step); false for numbers printed in a table",
    )

    _c = field_validator("conduction", mode="before")(lambda v: _word(v, _CONDUCTIONS))
    _n = field_validator("db_hl", mode="before")(_number)

    @field_validator("frequency_hz", mode="before")
    @classmethod
    def _frequency(cls, value: Any) -> Any:
        if isinstance(value, str):
            text = value.strip().casefold().replace(",", ".")
            match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(khz|k)?\s*(hz)?", text)
            if match:
                number = float(match.group(1)) * (1000 if match.group(2) else 1)
                return round(number)
        if isinstance(value, float):
            return round(value)
        return value


class HearingTeoaeValue(_EarValue):
    reproducibility_pct: float | None = Field(default=None, description="Reproducibility in percent as printed")
    snr_db: float | None = Field(default=None, description="Signal-to-noise ratio (SNR) in dB as printed")
    stability_pct: float | None = Field(default=None, description="'Stabilität' (stimulus stability) in % as printed")
    peak_db: float | None = Field(default=None, description="'Peak' in dB as printed")

    _n = field_validator("reproducibility_pct", "snr_db", "stability_pct", "peak_db", mode="before")(_number)


_DIRECTION = "Nystagmus direction in column 'Richtung': 'right' (R) or 'left' (L) as printed"
_BEATS = "Beat count in column 'Schlagzahl' as printed, with sign (whole number)"
_GLP = "Slow-phase velocity (GLP/SPV) in °/s in column 'GLP [°/s]' as printed, with sign"
_TIME = "Time in s in column 't [s]' as printed"


class HearingCaloricValue(_EarValue):
    """One irrigation run: a row such as 'LU 44° R' of the caloric table."""

    ear: Ear = Field(description="Irrigated ear: the letter at the end of the row label ('LU 44° R' -> 'right')")
    temperature_c: Literal[30, 44] = Field(description="Irrigation temperature: 30 (cold) or 44 (warm) °C")
    medium: Literal["air", "water"] | None = Field(
        default=None, description="Irrigation medium from the row label: 'LU' (Luft) -> 'air', 'WA'/'Wasser' -> 'water'"
    )
    direction: Ear | None = Field(default=None, description=_DIRECTION)
    beats: int | None = Field(default=None, description=_BEATS)
    glp_deg_per_second: float | None = Field(default=None, description=_GLP)
    time_s: float | None = Field(default=None, description=_TIME)

    _m = field_validator("medium", mode="before")(lambda v: _word(v, _MEDIA))
    _r = field_validator("direction", mode="before")(lambda v: _word(v, _EARS))
    _i = field_validator("beats", "temperature_c", mode="before")(_integer)
    _n = field_validator("glp_deg_per_second", "time_s", mode="before")(_number)


class HearingSpontaneousValue(BaseModel):
    """Row 'SPN' (spontaneous nystagmus) of the caloric table and the line 'Spontannystagmus: …' below it."""

    direction: Ear | None = Field(default=None, description=_DIRECTION)
    beats: int | None = Field(default=None, description=_BEATS)
    glp_deg_per_second: float | None = Field(default=None, description=_GLP)
    time_s: float | None = Field(default=None, description=_TIME)
    considered: bool | None = Field(
        default=None,
        description="'Spontannystagmus: berücksichtigt' -> true, 'Spontannystagmus: nicht berücksichtigt' -> false",
    )

    _r = field_validator("direction", mode="before")(lambda v: _word(v, _EARS))
    _i = field_validator("beats", mode="before")(_integer)
    _n = field_validator("glp_deg_per_second", "time_s", mode="before")(_number)
    _c = field_validator("considered", mode="before")(_considered)


class HearingCaloricComparisonValue(BaseModel):
    """Summary row 'SD %' or 'RU': each number under the column it is printed under."""

    beats: float | None = Field(default=None, description="Number printed under column 'Schlagzahl'")
    glp: float | None = Field(default=None, description="Number printed under column 'GLP [°/s]'")
    time_s: float | None = Field(default=None, description="Number printed under column 't [s]'")

    _n = field_validator("beats", "glp", "time_s", mode="before")(_number)


class HearingCaloricSummaryValue(BaseModel):
    spontaneous: HearingSpontaneousValue | None = Field(default=None, description="Row 'SPN' and its line")
    side_difference: HearingCaloricComparisonValue | None = Field(
        default=None, description="Row 'SD %' (Seitendifferenz), percentages as printed"
    )
    directional_preponderance: HearingCaloricComparisonValue | None = Field(
        default=None, description="Row 'RU' (Richtungsüberwiegen), as printed"
    )


class HearingPayload(BaseModel):
    performed_on: date | None = Field(default=None, description="Examination date as printed")
    provider_name: str | None = Field(default=None, max_length=200, description="Practice/clinic as printed")
    audiogram: list[HearingAudiogramValue] = Field(
        default_factory=list, description="Pure-tone audiogram: one entry per ear, conduction and frequency"
    )
    teoae: list[HearingTeoaeValue] = Field(default_factory=list, description="TEOAE: at most one entry per ear")
    caloric: list[HearingCaloricValue] = Field(
        default_factory=list, description="Caloric test: one entry per irrigation run (ear and temperature)"
    )
    caloric_summary: HearingCaloricSummaryValue | None = Field(
        default=None, description="Caloric test: rows 'SPN', 'SD %' and 'RU'; null if not printed"
    )

    _d = field_validator("performed_on", mode="before")(parse_german_date)


def _audiogram_key(value: HearingAudiogramValue | Any) -> tuple[str, str, int]:
    return (value.ear, value.conduction, value.frequency_hz)


def _without_doubtful_chart_values(
    values: list[HearingAudiogramValue], ctx: CaptureContext
) -> list[HearingAudiogramValue]:
    """Printed numbers win: a value read from the chart is dropped where a printed one has the same point. A model
    that only got the recognised text (method ``llm``, no page image) cannot have read a chart, so its "chart"
    values are dropped as well."""
    if ctx.extra.get("method") == "llm":
        return [value for value in values if not value.from_chart]
    printed = {_audiogram_key(value) for value in values if not value.from_chart}
    return [value for value in values if not (value.from_chart and _audiogram_key(value) in printed)]


def _caloric_key(value: HearingCaloricValue | Any) -> tuple[str, int]:
    return (value.ear, value.temperature_c)


def _measured_run(value: HearingCaloricValue) -> bool:
    """A run holds at least one value of the table (the label alone - ear, temperature, medium - is no value)."""
    return _filled(value, "ear", "temperature_c", "medium")


def _dedupe(values: list[Any], key: Any) -> list[Any]:
    """Drop exact repeats (same key and same values); differing values for one key stay for the checks."""
    seen: set[Any] = set()
    out = []
    for value in values:
        marker = (key(value), value.model_dump_json())
        if marker not in seen:
            seen.add(marker)
            out.append(value)
    return out


def _summary_rows(summary: HearingCaloricSummaryValue | HearingCaloricSummary | None) -> dict[str, Any]:
    """The filled rows of a caloric summary as plain dicts (snake_case)."""
    if summary is None:
        return {}
    rows = {name: getattr(summary, name) for name in SUMMARY_ROWS}
    return {name: row.model_dump(by_alias=False) for name, row in rows.items() if _filled(row)}


def merge_measurements(stored: dict[str, Any] | None, payload: HearingPayload) -> HearingMeasurements:
    """Values of the payload replace stored values with the same key; all other stored values stay.

    Keys: audiogram point (ear, conduction, frequency), TEOAE ear, caloric run (ear, temperature) and each row of
    the caloric summary (SPN, "SD %", "RU"); an entry of the payload replaces the stored entry as a whole.
    """
    current = HearingMeasurements.model_validate(stored or {})
    audiogram = {_audiogram_key(v): v.model_dump(by_alias=False) for v in current.audiogram}
    audiogram.update({_audiogram_key(v): v.model_dump(by_alias=False) for v in payload.audiogram})
    teoae = {v.ear: v.model_dump(by_alias=False) for v in current.teoae}
    teoae.update({v.ear: v.model_dump(by_alias=False) for v in payload.teoae if _filled(v, "ear")})
    caloric = {_caloric_key(v): v.model_dump(by_alias=False) for v in current.caloric}
    caloric.update({_caloric_key(v): v.model_dump(by_alias=False) for v in payload.caloric if _measured_run(v)})
    summary = _summary_rows(current.caloric_summary) | _summary_rows(payload.caloric_summary)
    order = {"right": 0, "left": 1, "air": 0, "bone": 1}
    return HearingMeasurements.model_validate(
        {
            "audiogram": sorted(
                audiogram.values(), key=lambda v: (order[v["ear"]], order[v["conduction"]], v["frequency_hz"])
            ),
            "teoae": sorted(teoae.values(), key=lambda v: order[v["ear"]]),
            "caloric": sorted(caloric.values(), key=lambda v: (order[v["ear"]], v["temperature_c"])),
            "caloric_summary": summary or None,
        }
    )


def _linked_procedure(session: Session, person_id: str, document_id: str) -> Procedure | None:
    """The examination that has the document as its report; with several, the newest one that is about hearing."""
    ids = session.scalars(
        select(Link.from_id).where(
            Link.from_type == service.ENTITY,
            Link.to_type == "document",
            Link.to_id == document_id,
            Link.relation == service.REPORT_RELATION,
            Link.person_id == person_id,
        )
    ).all()
    rows = list(
        session.scalars(
            select(Procedure)
            .where(Procedure.id.in_(ids), Procedure.person_id == person_id)
            .order_by(Procedure.performed_on.desc(), Procedure.created_at.desc())
        )
    )
    return next((row for row in rows if service.is_about_hearing(row)), rows[0] if rows else None)


def _same_day_examination(session: Session, person_id: str, performed_on: date) -> Procedure | None:
    """A hearing examination of the person on that day: photos of one printout read one by one (from Dokumente)
    end up in one examination instead of one each."""
    rows = session.scalars(
        select(Procedure)
        .where(Procedure.person_id == person_id, Procedure.performed_on == performed_on)
        .order_by(Procedure.created_at.desc())
    )
    return next((row for row in rows if service.is_about_hearing(row)), None)


class HearingSchema(CaptureSchema[HearingPayload]):
    kind: ClassVar[str] = "procedures.hearing"
    module: ClassVar[str] = "procedures"
    document_kinds: ClassVar[list[str]] = ["examination_report", "photo", "other", "letter"]
    payload_model = HearingPayload
    label: ClassVar[dict[str, str]] = {"de": "Hörtest: Messwerte", "en": "Hearing test: measurements"}
    # Thresholds such as 10 or 20 occur everywhere in an audiogram table, so a "found in text" mark would mean
    # nothing; the person compares the numbers with the photo shown beside them.
    verbatim_fields: ClassVar[frozenset[str] | None] = frozenset({"performed_on", "provider_name"})
    # A photo placed at the ear is offered this reading first.
    body_areas: ClassVar[tuple[str, ...]] = ("ear",)

    def prompt(self, ctx: CaptureContext) -> str:
        return (
            "Ausdruck eines Hörtests oder ein Foto davon (Tonaudiogramm, TEOAE, kalorische Prüfung).\n"
            "- Tonaudiogramm: Hörschwelle in dB HL je Frequenz in Hz, getrennt nach Ohr (rechts/links) und nach "
            "Luftleitung und Knochenleitung.\n"
            "  - Gedruckte Zahlen gehen vor: Steht eine Wertetabelle auf dem Ausdruck (meist unter oder neben dem "
            "Diagramm), übernimm die Zahlen genau wie gedruckt; from_chart bleibt dann false.\n"
            "  - Ist das Tonaudiogramm nur als Diagramm gedruckt (Symbole auf einem Raster, Frequenz waagrecht, dB HL "
            "senkrecht) und siehst du die Seite als Bild, lies die Hörschwelle aus dem Diagramm ab (das ist hier "
            "ausdrücklich erlaubt) und setze für jeden so abgelesenen Wert from_chart auf true. Aus erkanntem Text "
            "allein liest du kein Diagramm ab.\n"
            "  - Abgelesen wird nur, wo ein Symbol steht, und nur an den beschrifteten Frequenzen (meist 125, 250, "
            "500, 750, 1000, 1500, 2000, 3000, 4000, 6000, 8000 Hz). dB HL ist die Höhe der Symbolmitte an der "
            "beschrifteten dB-Achse, gerundet auf die nächste 5-dB-Stufe des Rasters. Die dB-Achse zählt meist von "
            "oben (−10 oder 0) nach unten (bis 120).\n"
            "  - Ohr und Leitung nur nach der Beschriftung: Legende, Überschrift des Diagramms (z. B. getrennte "
            "Diagramme „rechts“ und „links“ bzw. R und L) oder Beschriftung der Kurven. Die übliche Zeichenregel "
            "(rechts: O Luftleitung, < oder [ Knochenleitung; links: X Luftleitung, > oder ] Knochenleitung) "
            "darfst du nur anwenden, wenn Legende oder Überschrift sie bestätigen, etwa ein Diagramm „rechts“, das "
            "nur O und < bzw. [ zeigt. Nie nach Farben entscheiden. Bleibt Ohr oder Leitung offen, lass den Wert "
            "weg.\n"
            "  - Symbole mit Pfeil (keine Antwort bis zur Grenze des Geräts) lässt du weg. Linien zwischen den "
            "Symbolen sind keine Messpunkte: Lies nichts zwischen den Symbolen ab, ergänze und interpoliere nichts. "
            "Ist ein Symbol nicht eindeutig zu lesen, lass den Wert weg.\n"
            "- TEOAE: je Ohr die Reproduzierbarkeit in %, den Signal-Rausch-Abstand (SNR) in dB, die Stabilität in % "
            "und den Peak in dB, jeweils nur, falls gedruckt.\n"
            "- Kalorische Prüfung (Kalorik, VNG): eine Tabelle mit den Spalten „Richtung“, „Schlagzahl“, „GLP [°/s]“ "
            "und „t [s]“. Jede Spülung ist eine Zeile wie „LU 44° R“: Medium (LU = Luft → air, WA oder Wasser → "
            "water), Spültemperatur (30 °C kalt, 44 °C warm) und gespültes Ohr (R/L) → ein Eintrag in caloric. Dazu "
            "aus derselben Zeile die Richtung des Nystagmus (R/L), die Schlagzahl, die GLP (maximale Geschwindigkeit "
            "der langsamen Phase) in °/s und t in s, mit Vorzeichen wie gedruckt.\n"
            "- Zeile „SPN“ (Spontannystagmus): dieselben Spalten in caloric_summary.spontaneous. Steht darunter "
            "„Spontannystagmus: berücksichtigt“, ist considered true; bei „nicht berücksichtigt“ false.\n"
            "- Zeilen „SD %“ (Seitendifferenz) und „RU“ (Richtungsüberwiegen): jede Zahl zu der Spalte, unter der sie "
            "gedruckt ist (Schlagzahl → beats, GLP → glp, t → time_s); was in einer Spalte nicht steht, bleibt leer.\n"
            "- Werte aus dem Schmetterlingsdiagramm oder einer anderen Kurve (z. B. der TEOAE-Antwort) liest du nicht "
            "ab; die einzige Ausnahme ist das Tonaudiogramm wie oben beschrieben.\n"
            "- Übernimm jede gedruckte Zahl genau so, wie sie gedruckt ist. Rechne nichts aus, ergänze nichts und "
            "bewerte nichts.\n"
            "- Rechts und links nur nach der Beschriftung (R, rechts, right, L, links, left) oder der Legende, nie "
            "nach Farben raten.\n"
            "- Untersuchungsdatum und Praxis nur, wenn sie gedruckt sind.\n"
            "- Fehlt ein Teil auf dem Ausdruck, lass die Liste leer bzw. setze caloric_summary auf null."
        )

    def normalize(self, payload: HearingPayload, ctx: CaptureContext) -> HearingPayload:
        rows = _summary_rows(payload.caloric_summary)
        return payload.model_copy(
            update={
                "provider_name": " ".join(payload.provider_name.split()) or None if payload.provider_name else None,
                "audiogram": _dedupe(_without_doubtful_chart_values(payload.audiogram, ctx), _audiogram_key),
                "teoae": _dedupe([v for v in payload.teoae if _filled(v, "ear")], lambda v: v.ear),
                "caloric": _dedupe([v for v in payload.caloric if _measured_run(v)], _caloric_key),
                "caloric_summary": HearingCaloricSummaryValue.model_validate(rows) if rows else None,
            }
        )

    def checks(self, payload: HearingPayload, ctx: CaptureContext) -> list[CaptureCheck]:
        lang = ctx.lang
        out: list[CaptureCheck] = []
        if not (payload.audiogram or payload.teoae or payload.caloric or payload.caloric_summary):
            out.append(CaptureCheck(rule="values_present", status="fail", message=t("capture.hearing_empty", lang)))
        low, high = AUDIOGRAM_RANGE
        for position, value in enumerate(payload.audiogram):
            if not low <= value.db_hl <= high:
                out.append(
                    CaptureCheck(
                        item=f"/audiogram/{position}/db_hl",
                        rule="plausible",
                        status="fail",
                        message=t("capture.hearing_db_range", lang),
                    )
                )
            if not FREQUENCY_RANGE[0] <= value.frequency_hz <= FREQUENCY_RANGE[1]:
                out.append(
                    CaptureCheck(
                        item=f"/audiogram/{position}/frequency_hz",
                        rule="plausible",
                        status="fail",
                        message=t("capture.hearing_frequency_range", lang),
                    )
                )
        for position, value in enumerate(payload.teoae):
            for name in ("reproducibility_pct", "stability_pct"):
                percent = getattr(value, name)
                if percent is not None and not 0 <= percent <= 100:
                    out.append(
                        CaptureCheck(
                            item=f"/teoae/{position}/{name}",
                            rule="plausible",
                            status="fail",
                            message=t("capture.hearing_percent_range", lang),
                        )
                    )
        spontaneous = payload.caloric_summary.spontaneous if payload.caloric_summary else None
        timed = [(f"/caloric/{position}/time_s", run.time_s) for position, run in enumerate(payload.caloric)]
        timed.append(("/caloric_summary/spontaneous/time_s", spontaneous.time_s if spontaneous else None))
        for item, seconds in timed:
            if seconds is not None and seconds < 0:
                out.append(
                    CaptureCheck(
                        item=item, rule="plausible", status="fail", message=t("capture.hearing_time_range", lang)
                    )
                )
        for name, values, key in (
            ("audiogram", payload.audiogram, _audiogram_key),
            ("teoae", payload.teoae, lambda v: v.ear),
            ("caloric", payload.caloric, _caloric_key),
        ):
            seen: dict[Any, int] = {}
            for position, value in enumerate(values):
                if key(value) in seen:
                    out.append(
                        CaptureCheck(
                            item=f"/{name}/{position}",
                            rule="unique",
                            status="fail",
                            message=t("capture.hearing_duplicate", lang),
                        )
                    )
                seen.setdefault(key(value), position)
        if payload.performed_on is not None and ctx.today is not None and payload.performed_on > ctx.today:
            out.append(
                CaptureCheck(
                    item="/performed_on", rule="date_not_future", status="warn", message=t("capture.date_future", lang)
                )
            )
        return out

    def apply(self, payload: HearingPayload, ctx: CaptureContext, session: Session) -> list[EntityRef]:
        document = session.get(Document, ctx.document_id) if ctx.document_id else None
        if document is not None and document.person_id != ctx.person_id:
            document = None
        procedure = _linked_procedure(session, ctx.person_id, document.id) if document is not None else None
        if procedure is None:
            performed_on = payload.performed_on or (document.document_date if document is not None else None)
            if performed_on is None:
                raise bad_request("missing_date", "The examination date is required")
            procedure = _same_day_examination(session, ctx.person_id, performed_on)
            if procedure is None:
                procedure = Procedure(
                    person_id=ctx.person_id,
                    kind="function_test",
                    title=t("hearing.default_title", ctx.lang),
                    body_region=t("hearing.default_region", ctx.lang),
                    performed_on=performed_on,
                    provider_text=payload.provider_name,
                    origin="capture",
                )
                session.add(procedure)
                session.flush()
            if document is not None:
                service.link_report(session, procedure, document.id, ctx.user.id if ctx.user else None)
        try:
            merged = merge_measurements(procedure.hearing_measurements, payload)
        except ValidationError as error:
            raise bad_request("invalid_measurements", "The values cannot be stored as they are") from error
        procedure.hearing_measurements = merged.model_dump(mode="json", by_alias=False)
        return [EntityRef(type=service.ENTITY, id=procedure.id, label=procedure.title)]
