"""Summary contract: person overviews assembled from many modules without modules importing each other.

Purposes:
* ``emergency``     - Notfallübersicht (allergies, active conditions, current medication, blood group ...)
* ``doctor_visit``  - Arztbesuch-Zusammenfassung (what to bring to the next appointment)

A provider returns zero or more sections for a purpose. ``title_key``/``label_key`` are frontend i18n keys
(``"<module>.summary.<key>"``); ``title``/``label`` are display fallbacks. Providers must be read-only and
fast; the emergency view must work without AI and without Thea.

Optional (additive): ``sections(..., lang="de")`` - providers that declare a ``lang`` keyword get the reader's UI
language (``de``/``en``) for fallback and detail texts; older providers without it keep working (German).
``SummaryItem.url`` is filled by the core from the entity registry when the provider leaves it empty.
"""

from __future__ import annotations

from typing import Literal, Protocol, runtime_checkable

from pydantic import Field
from sqlalchemy.orm import Session

from app.schemas import ApiModel, EntityRef

SummaryPurpose = Literal["emergency", "doctor_visit"]
SUMMARY_PURPOSES: tuple[str, ...] = ("emergency", "doctor_visit")


class SummaryItem(ApiModel):
    label: str
    value: str = ""
    detail: str | None = None
    label_key: str | None = None  # optional i18n key for ``label``
    tone: Literal["neutral", "beachten"] = "neutral"  # "beachten" = sober highlight, never alarm colours
    source_ref: EntityRef | None = None
    url: str | None = None  # frontend route of source_ref (filled by the core from the entity registry)


class SummarySection(ApiModel):
    key: str  # unique per response, e.g. "allergies"
    title_key: str  # i18n key, e.g. "allergies.summary.title"
    title: str = ""  # fallback text
    module: str = ""
    order: int = 100  # ascending; core person data uses 0
    items: list[SummaryItem] = Field(default_factory=list)
    empty_text: str | None = None  # e.g. "Keine Allergien erfasst" (shown when items is empty)


@runtime_checkable
class SummaryProvider(Protocol):
    module: str

    def sections(self, session: Session, person_id: str, purpose: SummaryPurpose) -> list[SummarySection]:
        """Optionally also ``lang: str = "de"`` (keyword) - see the module docstring."""
        ...
