"""Shared API schema building blocks.

Rules (docs/architecture.md "API-Konventionen"):
* every request/response model derives from :class:`ApiModel` -> JSON is camelCase, Python stays snake_case
* lists are returned as :class:`Page` ``{items, total}``
* errors are ``{"detail": {"code": "...", "message": "..."}}`` (see :mod:`app.errors`)
* dates ``YYYY-MM-DD``, datetimes ISO 8601 with timezone (UTC ``Z``), ids are strings
"""

from __future__ import annotations

from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

T = TypeVar("T")


class ApiModel(BaseModel):
    """Base for all API models: camelCase JSON, accepts snake_case too, reads ORM attributes."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
        from_attributes=True,
        # response schemas list defaulted fields as required (they are always serialized) -> exact TS types
        json_schema_serialization_defaults_required=True,
    )


class Page(ApiModel, Generic[T]):
    """Standard list response."""

    items: list[T]
    total: int


class EntityRef(ApiModel):
    """Reference to any entity: ``type`` is the registered entity type (``document``, ``observation`` ...)."""

    type: str
    id: str
    label: str = ""


class ErrorDetail(ApiModel):
    code: str
    message: str


class ErrorResponse(ApiModel):
    detail: ErrorDetail


class OkResponse(ApiModel):
    ok: bool = True
