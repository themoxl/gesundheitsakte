"""API models of the medications module (camelCase JSON via ``ApiModel``)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.modules.medications.bmp import BmpPlan
from app.schemas import ApiModel

MedicationStatus = Literal["active", "paused", "stopped"]
ScheduleKind = Literal["structured", "text"]
DOSE_RE = r"^[0-9 ,./½¼¾⅓⅔⅛\-]{0,16}$"


class Ingredient(ApiModel):
    name: str = Field(min_length=1, max_length=200)
    strength: str | None = Field(default=None, max_length=120)


class ScheduleInput(ApiModel):
    """As prescribed: either the four BMP slots (values as written) or a free text."""

    kind: ScheduleKind = "structured"
    morning: str | None = Field(default=None, max_length=16, pattern=DOSE_RE)
    midday: str | None = Field(default=None, max_length=16, pattern=DOSE_RE)
    evening: str | None = Field(default=None, max_length=16, pattern=DOSE_RE)
    night: str | None = Field(default=None, max_length=16, pattern=DOSE_RE)
    text: str | None = Field(default=None, max_length=300)
    unit: str | None = Field(default=None, max_length=60)
    unit_code: str | None = Field(default=None, max_length=4)
    weekday: int | None = Field(default=None, ge=1, le=7)
    valid_from: date | None = None

    @model_validator(mode="after")
    def _consistent(self) -> ScheduleInput:
        if self.kind == "text":
            if not (self.text and self.text.strip()):
                raise ValueError("text schedule needs a text")
            self.morning = self.midday = self.evening = self.night = None
        else:
            self.text = None
        return self


class DoseScheduleRead(ApiModel):
    id: str
    medication_id: str
    kind: ScheduleKind
    morning: str | None
    midday: str | None
    evening: str | None
    night: str | None
    text: str | None
    unit: str | None
    unit_code: str | None
    weekday: int | None
    valid_from: date
    valid_to: date | None
    label: str
    daily_amount: float | None


class ReachRead(ApiModel):
    """Days of supply from linked stock (pharmacy) and the current schedule - arithmetic, not advice."""

    status: Literal["ok", "inactive", "as_needed", "no_schedule", "no_stock", "unit_mismatch"]
    daily_amount: float | None = None
    unit: str | None = None
    stock: float | None = None
    days: int | None = None
    counted_on: date | None = None
    reach_until: date | None = None
    reorder_by: date | None = None


class MedicationBase(ApiModel):
    name: str = Field(min_length=1, max_length=300)
    ingredients: list[Ingredient] = Field(default_factory=list, max_length=20)
    strength: str | None = Field(default=None, max_length=120)
    form: str | None = Field(default=None, max_length=120)
    pzn: str | None = Field(default=None, max_length=12)
    atc: str | None = Field(default=None, max_length=10)
    reason: str | None = Field(default=None, max_length=2000)
    prescriber_id: str | None = None
    prescriber_name: str | None = Field(default=None, max_length=200)
    start_date: date | None = None
    end_date: date | None = None
    status: MedicationStatus = "active"
    as_needed: bool = False
    instructions: str | None = Field(default=None, max_length=2000)
    notes: str | None = Field(default=None, max_length=10000)

    @field_validator("atc")
    @classmethod
    def _atc(cls, value: str | None) -> str | None:
        return value.strip().upper() or None if value else None


class MedicationCreate(MedicationBase):
    person_id: str
    schedule: ScheduleInput | None = None


class MedicationUpdate(ApiModel):
    name: str | None = Field(default=None, min_length=1, max_length=300)
    ingredients: list[Ingredient] | None = Field(default=None, max_length=20)
    strength: str | None = Field(default=None, max_length=120)
    form: str | None = Field(default=None, max_length=120)
    pzn: str | None = Field(default=None, max_length=12)
    atc: str | None = Field(default=None, max_length=10)
    reason: str | None = Field(default=None, max_length=2000)
    prescriber_id: str | None = None
    prescriber_name: str | None = Field(default=None, max_length=200)
    start_date: date | None = None
    end_date: date | None = None
    status: MedicationStatus | None = None
    as_needed: bool | None = None
    instructions: str | None = Field(default=None, max_length=2000)
    notes: str | None = Field(default=None, max_length=10000)


class MedicationRead(ApiModel):
    id: str
    person_id: str
    name: str
    ingredients: list[Ingredient]
    strength: str | None
    form: str | None
    form_code: str | None
    pzn: str | None
    atc: str | None
    atc_name: str | None = None
    reason: str | None
    prescriber_id: str | None
    prescriber_name: str | None
    prescriber_label: str | None = None
    start_date: date | None
    end_date: date | None
    status: MedicationStatus
    as_needed: bool
    instructions: str | None
    notes: str | None
    source: str
    bmp_instance: str | None
    bmp_section: str | None
    document_id: str | None
    schedule: DoseScheduleRead | None = None
    reach: ReachRead | None = None
    created_at: datetime
    updated_at: datetime


class MedicationDetail(MedicationRead):
    schedules: list[DoseScheduleRead] = Field(default_factory=list)


class PlanRow(ApiModel):
    medication_id: str
    name: str
    ingredients: str | None
    strength: str | None
    form: str | None
    morning: str | None
    midday: str | None
    evening: str | None
    night: str | None
    dosage_text: str | None
    weekday: int | None
    unit: str | None
    instructions: str | None
    reason: str | None


class PlanSection(ApiModel):
    key: str
    title: str
    rows: list[PlanRow]


class PlanPerson(ApiModel):
    id: str
    display_name: str
    birth_date: date | None


class MedicationPlanRead(ApiModel):
    """Printable plan in BMP-like layout (active medications only)."""

    person: PlanPerson
    generated_at: datetime
    last_changed_at: datetime | None
    sections: list[PlanSection]


class AtcRead(ApiModel):
    code: str
    name: str
    level: int


class AtcStatus(ApiModel):
    count: int
    source_version: str | None


class PznRead(ApiModel):
    pzn: str
    valid: bool
    name: str
    strength: str | None
    form: str | None
    pack_size: float | None
    pack_unit: str | None
    ingredients: list[Ingredient]
    atc: str | None
    source: str
    updated_at: datetime


class PznUpsert(ApiModel):
    name: str = Field(min_length=1, max_length=300)
    strength: str | None = Field(default=None, max_length=120)
    form: str | None = Field(default=None, max_length=120)
    pack_size: float | None = Field(default=None, ge=0, le=100000)
    pack_unit: str | None = Field(default=None, max_length=40)
    ingredients: list[Ingredient] = Field(default_factory=list, max_length=20)
    atc: str | None = Field(default=None, max_length=10)


class BmpCode(ApiModel):
    """One scanned DataMatrix: decoded text and/or the raw bytes (base64, decoded as ISO-8859-1)."""

    text: str | None = Field(default=None, max_length=8000)
    data_base64: str | None = Field(default=None, max_length=12000)


class BmpParseRequest(ApiModel):
    codes: list[BmpCode] = Field(min_length=1, max_length=20)
    person_id: str | None = None
    create_capture: bool = False


class BmpParseResult(ApiModel):
    plan: BmpPlan
    resolved_names: dict[str, str] = Field(default_factory=dict)  # PZN -> name from the local cache
    patient_matches: bool | None = None  # compared with the person (birth date / family name)
    capture_id: str | None = None


class BmpMergeRequest(ApiModel):
    bmp_capture_id: str
    photo_capture_id: str


class AtcImportResult(ApiModel):
    imported: int
    source_version: str | None
