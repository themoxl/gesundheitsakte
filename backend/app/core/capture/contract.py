"""Capture ("Erfassen und Prüfen", plan.md §7) contract.

A module that can be filled from documents/photos/barcodes registers a :class:`CaptureSchema` via
``Plugin(capture_schemas=[...])``. The capture core stores the (AI- or parser-) extracted payload as a
``Capture`` row, runs ``normalize`` + ``checks`` and, after the user confirmed it in the review queue,
calls ``apply`` which writes the module's tables and returns references to what was created.

Without AI, captures can still be created from fixed parsers or barcodes (``POST /api/v1/capture``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING, Any, ClassVar, Generic, Literal, TypeVar

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.schemas import ApiModel, EntityRef

if TYPE_CHECKING:
    from app.core.auth.models import User
    from app.core.documents.contract import DocumentText

P = TypeVar("P", bound=BaseModel)

CheckStatus = Literal["ok", "warn", "fail"]


class CaptureCheck(ApiModel):
    """One visible check mark (plan.md §7 step 6)."""

    item: str | None = None  # JSON pointer into the payload, e.g. "/items/3/value"; None = whole capture
    rule: str  # "verbatim" | "plausible" | "mapped" | "date_not_future" | "unit_matches" | ...
    status: CheckStatus
    message: str  # short, localised or neutral; no values in logs
    page_no: int | None = None  # where the evidence is (document page)
    bbox: list[float] | None = None  # normalised [x0, y0, x1, y1] on that page


@dataclass
class CaptureContext:
    """Everything ``normalize``/``checks``/``apply`` may need besides the payload.

    ``session`` is the request's (or job's) database session - read-only use in ``normalize``/``checks``
    (catalog lookups, duplicate checks); ``apply`` gets it as an argument as well. ``extra`` carries
    ``capture_id`` and ``method`` (``llm`` | ``vision`` | ``parser`` | ``barcode`` | ``manual``) when the context
    belongs to a stored capture. ``session`` is ``None`` only in unit tests that build a context by hand.
    """

    person_id: str
    user: User | None = None
    document_id: str | None = None
    document_text: DocumentText | None = None  # text of the source document (if any)
    lang: str = "de"
    today: date | None = None
    extra: dict[str, Any] = field(default_factory=dict)
    session: Session | None = None


class CaptureSchema(Generic[P]):
    """Base class for capture schemas. Override the class attributes and ``apply``.

    ``kind``            unique id, convention ``"<module>.<what>"`` e.g. ``"labs.lab_report"``
    ``module``          owning plugin name
    ``document_kinds``  document kinds this schema can extract from (``["lab_report"]``)
    ``payload_model``   pydantic model of the payload (its JSON schema goes to the LLM)
    ``schema_version``  bump when ``payload_model`` changes incompatibly
    ``body_areas``      body areas whose documents this schema suits best (``("ear",)``): extracting from a
                        document placed there offers this schema first
    """

    kind: ClassVar[str]
    module: ClassVar[str]
    document_kinds: ClassVar[list[str]] = []
    payload_model: type[P]
    schema_version: ClassVar[int] = 1
    label: ClassVar[dict[str, str]] = {}  # {"de": "Laborbefund", "en": "Lab report"}
    # --- optional, additive (agent B); defaults keep existing schemas working -------------------
    generic_checks: ClassVar[bool] = True  # run the core checks (value_in_text, required) before ``checks``
    verbatim_exclude: ClassVar[frozenset[str]] = frozenset()  # field names the value_in_text check skips
    verbatim_fields: ClassVar[frozenset[str] | None] = None  # if set: only these field names are checked
    max_vision_pages: ClassVar[int] = 6  # pages sent as images to a vision model (scans)
    body_areas: ClassVar[tuple[str, ...]] = ()

    def json_schema(self) -> dict[str, Any]:
        return self.payload_model.model_json_schema()

    def parse(self, data: dict[str, Any]) -> P:
        return self.payload_model.model_validate(data)

    def prompt(self, ctx: CaptureContext) -> str:
        """Instructions for the LLM (the JSON schema is sent separately). Default: empty."""
        return ""

    def normalize(self, payload: P, ctx: CaptureContext) -> P:
        """Deterministic clean-up (decimal comma, units, aliases). Must not invent values."""
        return payload

    def checks(self, payload: P, ctx: CaptureContext) -> list[CaptureCheck]:
        """Checks per item (verbatim in text, plausible, mapped ...)."""
        return []

    def apply(self, payload: P, ctx: CaptureContext, session: Session) -> list[EntityRef]:
        """Write the confirmed payload into the module's tables. Do not commit; the caller commits."""
        raise NotImplementedError

    def learn(self, original: P, corrected: P, ctx: CaptureContext, session: Session) -> None:
        """Learn from human corrections (optional): called after ``apply`` when the confirmed payload differs
        from the AI extraction, e.g. to turn a corrected name into a user alias so the next extraction maps it
        automatically. Runs in a savepoint; errors are logged and never block the apply. Default: no-op."""
        return None

    def demo_payload(self, ctx: CaptureContext) -> P | None:
        """Optional synthetic payload for ``app seed-demo`` (a capture waiting in review). Default: none."""
        return None
