"""Export contract: every module makes its data exportable (plan.md §5 "Kein Lock-in").

``ExportProvider.export(session, person_id)`` returns ``{table_name: [row_dict, ...]}`` with JSON-safe
values (use :func:`model_rows`). ``person_id=None`` means "all persons" (admin export). The export core
(agent A) turns this into JSON + CSV files and the ``app export`` command.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Protocol, runtime_checkable

from sqlalchemy import select
from sqlalchemy.orm import Session


@runtime_checkable
class ExportProvider(Protocol):
    module: str

    def export(self, session: Session, person_id: str | None) -> dict[str, list[dict[str, Any]]]: ...


@runtime_checkable
class UserScopedExportProvider(ExportProvider, Protocol):
    def export_for_user(self, session: Session, person_id: str, user_id: str) -> dict[str, list[dict[str, Any]]]: ...


def _json_safe(value: Any) -> Any:
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


def model_rows(
    session: Session,
    model: type[Any],
    person_id: str | None,
    person_attr: str = "person_id",
    *,
    user_id: str | None = None,
) -> list[dict]:
    """All rows of ``model`` (optionally filtered by person) as dicts of column values."""
    query = select(model)
    if person_id is not None and person_attr:
        query = query.where(getattr(model, person_attr) == person_id)
    if user_id is not None:
        query = query.where(model.user_id == user_id)
    columns = [c.key for c in model.__table__.columns]
    return [{key: _json_safe(getattr(row, key)) for key in columns} for row in session.scalars(query)]


@dataclass
class ModelExportProvider:
    """Generic provider: exports whole tables. ``models`` are person-owned unless listed in ``global_models``."""

    module: str
    models: Sequence[type[Any]]
    global_models: Sequence[type[Any]] = ()

    def export(self, session: Session, person_id: str | None) -> dict[str, list[dict[str, Any]]]:
        out: dict[str, list[dict[str, Any]]] = {}
        for model in self.models:
            out[model.__tablename__] = model_rows(session, model, person_id)
        for model in self.global_models:
            out[model.__tablename__] = model_rows(session, model, None)
        return out
