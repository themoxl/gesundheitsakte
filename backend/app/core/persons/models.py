"""Person model + automatic ``data_version`` bump.

``person.data_version`` increases whenever a row with a ``person_id`` (any module) is inserted, updated or
deleted in a flush. Thea and other caches use it as invalidation key (thea.md §6) - modules get this for
free by having a ``person_id`` column (``PersonOwnedMixin``).

* Rows whose ``person_id`` is ``NULL`` (household items such as shared medicine-cabinet packages, family notes)
  bump the global counter ``data_counter['household']`` instead; :func:`household_version` reads it and Thea
  adds it to every context's data version.
* Bookkeeping tables opt out with the class attribute ``__data_version__ = False`` (jobs, API tokens): their
  status changes are not health data and must not invalidate caches.
"""

from __future__ import annotations

from datetime import date
from itertools import chain
from typing import Any

from sqlalchemy import JSON, String, Text, event, inspect, select, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base, IdMixin, TimestampMixin

HOUSEHOLD = "household"


class Person(IdMixin, TimestampMixin, Base):
    __tablename__ = "person"

    display_name: Mapped[str] = mapped_column(String(120))
    slug: Mapped[str] = mapped_column(String(80), unique=True)  # immutable: used in library paths
    birth_date: Mapped[date | None]
    sex_for_reference: Mapped[str | None] = mapped_column(String(16))  # female | male | unspecified
    blood_group: Mapped[str | None] = mapped_column(String(16))
    color: Mapped[str] = mapped_column(String(16), default="person-1")  # person-1..6 token or #rrggbb
    emergency_contacts: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    notes: Mapped[str | None] = mapped_column(Text)
    local_only: Mapped[bool] = mapped_column(default=False)  # per-person "Nur lokal" (plan.md §8)
    sort_order: Mapped[int] = mapped_column(default=0)
    data_version: Mapped[int] = mapped_column(default=0)


class DataCounter(Base):
    """Global change counters (key ``household``: rows without a person). Written by the flush listener only."""

    __tablename__ = "data_counter"
    __data_version__ = False

    key: Mapped[str] = mapped_column(String(32), primary_key=True)
    value: Mapped[int] = mapped_column(default=0)


def household_version(session: Session) -> int:
    """Change counter of person-less (household) rows; part of Thea's cache key."""
    return int(session.scalar(select(DataCounter.value).where(DataCounter.key == HOUSEHOLD)) or 0)


_MISSING = object()


@event.listens_for(Session, "after_flush")
def _bump_person_data_version(session: Session, _flush_context: Any) -> None:
    person_ids: set[str] = set()
    household = False
    for obj in chain(session.new, session.dirty, session.deleted):
        if isinstance(obj, Person):
            if obj in session.dirty:
                person_ids.add(obj.id)
            continue
        if getattr(type(obj), "__data_version__", True) is False:
            continue
        mapper = inspect(obj).mapper
        if "person_id" not in mapper.columns:
            continue
        person_id = obj.__dict__.get("person_id", None if obj in session.new else _MISSING)
        if isinstance(person_id, str):
            person_ids.add(person_id)
        elif person_id is None:
            household = True
    if person_ids:
        session.connection().execute(
            update(Person).where(Person.id.in_(person_ids)).values(data_version=Person.data_version + 1)
        )
    if household:
        session.connection().execute(
            sqlite_insert(DataCounter)
            .values(key=HOUSEHOLD, value=1)
            .on_conflict_do_update(index_elements=["key"], set_={"value": DataCounter.value + 1})
        )
