"""Person helpers usable from any module."""

from __future__ import annotations

import logging
import os
import shutil
import stat

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.persons.models import Person
from app.db import session_settings
from app.text import slugify

log = logging.getLogger(__name__)


def unique_slug(session: Session, base: str) -> str:
    base = slugify(base, max_length=32, fallback="person")
    candidate, n = base, 2
    while session.scalar(select(Person.id).where(Person.slug == candidate)) is not None:
        candidate = f"{base}-{n}"
        n += 1
    return candidate


def next_color(session: Session) -> str:
    count = session.scalar(select(func.count()).select_from(Person)) or 0
    return f"person-{count % 6 + 1}"


def get_person(session: Session, person_id: str) -> Person | None:
    return session.get(Person, person_id)


def delete_person_files(session: Session, person: Person) -> None:
    """Remove the person's originals and derived files (only on explicit person deletion)."""
    settings = session_settings(session)
    for directory in (settings.library_dir / person.slug, settings.derived_dir / person.id):
        if directory.is_dir():
            shutil.rmtree(directory, onexc=_force_remove)
            log.info("Removed files of deleted person %s", person.id)


def _force_remove(func, path, _exc):  # type: ignore[no-untyped-def]
    """Originals are stored read-only; make them writable before deleting (Windows)."""
    os.chmod(path, stat.S_IWRITE)
    func(path)
