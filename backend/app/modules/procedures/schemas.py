"""API models of the procedures module (camelCase JSON)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import Field, FiniteFloat, field_validator, model_validator

from app.schemas import ApiModel, EntityRef

ProcedureKind = Literal["mri", "ct", "xray", "ultrasound", "endoscopy", "surgery", "function_test", "other"]


def _strip(value: str | None) -> str | None:
    if value is None:
        return None
    value = " ".join(value.split())
    return value or None


class ProcedureCreate(ApiModel):
    person_id: str
    kind: ProcedureKind = "other"
    title: str = Field(min_length=1, max_length=300)
    body_region: str | None = Field(default=None, max_length=200)
    performed_on: date
    provider_id: str | None = None
    provider_text: str | None = Field(default=None, max_length=200)
    indication: str | None = None
    findings_summary: str | None = Field(default=None, description="Verbatim summary ('Beurteilung') of the report")
    note: str | None = None
    report_document_id: str | None = Field(default=None, description="Optional report document to link")

    _s = field_validator("title", "body_region", "provider_text")(_strip)


class ProcedureUpdate(ApiModel):
    kind: ProcedureKind | None = None
    title: str | None = Field(default=None, min_length=1, max_length=300)
    body_region: str | None = Field(default=None, max_length=200)
    performed_on: date | None = None
    provider_id: str | None = None
    provider_text: str | None = Field(default=None, max_length=200)
    indication: str | None = None
    findings_summary: str | None = None
    note: str | None = None

    _s = field_validator("title", "body_region", "provider_text")(_strip)


class ImagingStudyRef(ApiModel):
    id: str
    label: str = ""
    url: str | None = None
    available: bool = True  # False: linked study can no longer be resolved (module missing or study deleted)


class ProcedureRead(ApiModel):
    id: str
    person_id: str
    kind: ProcedureKind
    title: str
    body_region: str | None
    performed_on: date
    provider_id: str | None
    provider_name: str | None = None
    provider_text: str | None
    indication: str | None
    findings_summary: str | None
    note: str | None
    origin: str
    reports: list[EntityRef] = Field(default_factory=list)
    imaging_studies: list[ImagingStudyRef] = Field(default_factory=list)
    # show the hearing measurements: values recorded, or region or title name the ears
    hearing_available: bool = False
    created_at: datetime
    updated_at: datetime


class ReportLinkCreate(ApiModel):
    document_id: str


class ImagingLinkCreate(ApiModel):
    study_id: str


class ImagingStudyOptions(ApiModel):
    available: bool  # False = no imaging module (entity type "imaging_study") registered
    items: list[ImagingStudyRef] = Field(default_factory=list)


Ear = Literal["right", "left"]


class AudiogramPoint(ApiModel):
    ear: Ear
    conduction: Literal["air", "bone"]
    frequency_hz: int = Field(ge=20, le=20_000)
    db_hl: FiniteFloat = Field(ge=-30, le=150)


def _filled(model: ApiModel) -> bool:
    return any(getattr(model, name) is not None for name in type(model).model_fields)


class TeoaeMeasurement(ApiModel):
    ear: Ear
    reproducibility_pct: FiniteFloat | None = Field(default=None, ge=0, le=100)
    snr_db: FiniteFloat | None = None
    stability_pct: FiniteFloat | None = Field(default=None, ge=0, le=100)
    peak_db: FiniteFloat | None = None

    @model_validator(mode="after")
    def at_least_one_measurement(self) -> TeoaeMeasurement:
        if all(value is None for value in (self.reproducibility_pct, self.snr_db, self.stability_pct, self.peak_db)):
            raise ValueError("TEOAE needs at least one measured value")
        return self


class CaloricMeasurement(ApiModel):
    """One irrigation run as printed in the caloric table (e.g. the row "LU 44° R")."""

    ear: Ear  # stimulated ear
    temperature_c: Literal[30, 44]
    glp_deg_per_second: FiniteFloat | None = None
    medium: Literal["air", "water"] | None = None  # "LU" = Luft (air), "WA" = Wasser (water)
    direction: Ear | None = None  # nystagmus direction as printed (R/L)
    beats: int | None = None  # beat count ("Schlagzahl"), with sign as printed
    time_s: FiniteFloat | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def at_least_one_measurement(self) -> CaloricMeasurement:
        if all(value is None for value in (self.direction, self.beats, self.glp_deg_per_second, self.time_s)):
            raise ValueError("A caloric run needs at least one measured value")
        return self


class HearingSpontaneousNystagmus(ApiModel):
    """Row "SPN" of the caloric table and the line "Spontannystagmus: (nicht) berücksichtigt"."""

    direction: Ear | None = None
    beats: int | None = None
    glp_deg_per_second: FiniteFloat | None = None
    time_s: FiniteFloat | None = Field(default=None, ge=0)
    considered: bool | None = None


class HearingCaloricComparison(ApiModel):
    """Summary row of the caloric table ("SD %", "RU"): the percentages as printed under each column."""

    beats: FiniteFloat | None = None
    glp: FiniteFloat | None = None
    time_s: FiniteFloat | None = None


class HearingCaloricSummary(ApiModel):
    spontaneous: HearingSpontaneousNystagmus | None = None
    side_difference: HearingCaloricComparison | None = None  # "SD %" (Seitendifferenz)
    directional_preponderance: HearingCaloricComparison | None = None  # "RU" (Richtungsüberwiegen)

    @model_validator(mode="after")
    def drop_empty_rows(self) -> HearingCaloricSummary:
        for name in ("spontaneous", "side_difference", "directional_preponderance"):
            row = getattr(self, name)
            if row is not None and not _filled(row):
                setattr(self, name, None)
        return self


class HearingMeasurements(ApiModel):
    """Values transcribed or entered from the examination. Missing values are left out."""

    audiogram: list[AudiogramPoint] = Field(default_factory=list, max_length=512)
    teoae: list[TeoaeMeasurement] = Field(default_factory=list, max_length=2)
    caloric: list[CaloricMeasurement] = Field(default_factory=list, max_length=4)
    caloric_summary: HearingCaloricSummary | None = None  # rows SPN, "SD %" and "RU" of the caloric table

    def is_empty(self) -> bool:
        return not (self.audiogram or self.teoae or self.caloric or self.caloric_summary)

    @model_validator(mode="after")
    def drop_empty_summary(self) -> HearingMeasurements:
        if self.caloric_summary is not None and not _filled(self.caloric_summary):
            self.caloric_summary = None
        return self

    @model_validator(mode="after")
    def unique_measurement_keys(self) -> HearingMeasurements:
        if len({(point.ear, point.conduction, point.frequency_hz) for point in self.audiogram}) != len(self.audiogram):
            raise ValueError("Audiogram needs at most one measurement per ear, conduction and frequency")
        if len({measurement.ear for measurement in self.teoae}) != len(self.teoae):
            raise ValueError("TEOAE needs at most one measurement per ear")
        if len({(run.ear, run.temperature_c) for run in self.caloric}) != len(self.caloric):
            raise ValueError("Caloric testing needs at most one measurement per ear and temperature")
        return self
