"""API models of the pharmacy module."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import Field

from app.modules.medcommon.barcodes import PackageScan
from app.schemas import ApiModel

ItemStatus = Literal["in_stock", "used_up", "disposed"]
ExpiryPrecision = Literal["day", "month"]
ExpiryState = Literal["ok", "soon", "expired", "unknown"]
ItemScope = Literal["person", "household", "all"]
ReachStatus = Literal["ok", "inactive", "as_needed", "no_schedule", "no_stock", "unit_mismatch"]


class PharmacyItemBase(ApiModel):
    name: str = Field(min_length=1, max_length=300)
    pzn: str | None = Field(default=None, max_length=12)
    gtin: str | None = Field(default=None, max_length=14)
    batch: str | None = Field(default=None, max_length=40)
    serial: str | None = Field(default=None, max_length=40)
    expiry: date | None = None
    expiry_precision: ExpiryPrecision | None = None
    quantity: float | None = Field(default=None, ge=0, le=100000)
    remaining: float | None = Field(default=None, ge=0, le=100000)
    remaining_counted_on: date | None = None
    unit: str = Field(default="Stück", min_length=1, max_length=40)
    strength: str | None = Field(default=None, max_length=120)
    form: str | None = Field(default=None, max_length=120)
    location: str | None = Field(default=None, max_length=120)
    opened_at: date | None = None
    use_within_days: int | None = Field(default=None, ge=1, le=3650)
    medication_id: str | None = None
    status: ItemStatus = "in_stock"
    notes: str | None = Field(default=None, max_length=10000)
    raw_code: str | None = Field(default=None, max_length=400)


class PharmacyItemCreate(PharmacyItemBase):
    """``personId`` omitted/null = household item."""

    person_id: str | None = None
    source: Literal["manual", "scan", "photo"] = "manual"


class PharmacyReceiptPackage(PharmacyItemCreate):
    """Identical packs without individual serial numbers may be entered together."""

    count: int = Field(default=1, ge=1, le=50)


class PharmacyReceiptCreate(ApiModel):
    id: str = Field(pattern=r"^[0-9a-f]{32}$")
    received_on: date | None = None
    packages: list[PharmacyReceiptPackage] = Field(min_length=1, max_length=50)


class PharmacyReceiptRead(ApiModel):
    id: str
    received_on: date
    package_count: int


class PharmacyItemUpdate(ApiModel):
    """All optional (``exclude_unset``). ``personId: null`` moves the item to the household."""

    person_id: str | None = None
    name: str | None = Field(default=None, min_length=1, max_length=300)
    pzn: str | None = Field(default=None, max_length=12)
    gtin: str | None = Field(default=None, max_length=14)
    batch: str | None = Field(default=None, max_length=40)
    serial: str | None = Field(default=None, max_length=40)
    expiry: date | None = None
    expiry_precision: ExpiryPrecision | None = None
    quantity: float | None = Field(default=None, ge=0, le=100000)
    remaining: float | None = Field(default=None, ge=0, le=100000)
    remaining_counted_on: date | None = None
    unit: str | None = Field(default=None, min_length=1, max_length=40)
    strength: str | None = Field(default=None, max_length=120)
    form: str | None = Field(default=None, max_length=120)
    location: str | None = Field(default=None, max_length=120)
    opened_at: date | None = None
    use_within_days: int | None = Field(default=None, ge=1, le=3650)
    medication_id: str | None = None
    status: ItemStatus | None = None
    notes: str | None = Field(default=None, max_length=10000)


class PharmacyItemRead(ApiModel):
    id: str
    person_id: str | None
    household: bool
    name: str
    pzn: str | None
    pzn_valid: bool | None
    gtin: str | None
    batch: str | None
    serial: str | None
    expiry: date | None
    expiry_precision: ExpiryPrecision | None
    effective_expiry: date | None
    expiry_source: Literal["printed", "opened"] | None
    expiry_state: ExpiryState
    quantity: float | None
    remaining: float | None
    remaining_counted_on: date | None
    unit: str
    strength: str | None
    form: str | None
    location: str | None
    opened_at: date | None
    use_within_days: int | None
    medication_id: str | None
    medication_name: str | None
    receipt_id: str | None = None
    status: ItemStatus
    notes: str | None
    source: str
    raw_code: str | None
    document_id: str | None
    created_at: datetime
    updated_at: datetime


class PharmacyInventory(ApiModel):
    medication_id: str
    person_id: str
    name: str
    pzn: str | None = None
    items: list[PharmacyItemRead]
    receipts: list[PharmacyReceiptRead]


class PznInfo(ApiModel):
    pzn: str
    name: str
    strength: str | None
    form: str | None
    pack_size: float | None
    pack_unit: str | None


class ItemSuggestion(ApiModel):
    name: str | None
    pzn: str | None
    gtin: str | None
    batch: str | None
    serial: str | None
    expiry: date | None
    expiry_precision: ExpiryPrecision | None
    quantity: float | None
    unit: str | None
    strength: str | None
    form: str | None


class ScanParseRequest(ApiModel):
    raw: str = Field(min_length=1, max_length=2000)


class ScanParseResult(ApiModel):
    scan: PackageScan
    known: PznInfo | None = None  # name from the local PZN cache (None = ask once)
    duplicates: list[PharmacyItemRead] = Field(default_factory=list)  # same product and individual serial
    suggestion: ItemSuggestion


class ReachItem(ApiModel):
    medication_id: str
    person_id: str
    name: str
    status: ReachStatus
    schedule_label: str | None
    daily_amount: float | None
    unit: str | None
    stock: float | None
    days: int | None
    counted_on: date | None
    reach_until: date | None
    reorder_by: date | None
    item_count: int


class ExpiryCounts(ApiModel):
    ok: int = 0
    soon: int = 0
    expired: int = 0
    unknown: int = 0


class PharmacyOverview(ApiModel):
    counts: ExpiryCounts
    opened: int
    reach: list[ReachItem]
    soon_months: int
    lead_days: int


class PharmacySettingsRead(ApiModel):
    household_person_id: str | None
    reorder_lead_days: int


class PharmacySettingsUpdate(ApiModel):
    household_person_id: str | None = None
    reorder_lead_days: int | None = Field(default=None, ge=0, le=60)
