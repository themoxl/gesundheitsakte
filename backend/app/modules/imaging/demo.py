"""Demo seed (agent H calls this): imports one fictional synthetic head MR for ``jonas``. Does not commit."""

from __future__ import annotations

import datetime
import logging
import shutil

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.persons.models import Person
from app.db import new_id, session_settings
from app.modules.imaging.importer import import_paths
from app.modules.imaging.models import ImagingStudy
from app.modules.imaging.synthetic import generate_study

log = logging.getLogger(__name__)


def seed_demo(session: Session, persons: dict[str, str], today: datetime.date) -> None:
    """Create a purely fictional imaging study for the demo person ``jonas`` (skipped if the key is missing
    or a study already exists). Files land in DATA_DIR like a real import; the caller commits."""
    person_id = persons.get("jonas")
    if not person_id:
        return
    person = session.get(Person, person_id)
    if person is None:
        return
    if session.scalar(select(ImagingStudy.id).where(ImagingStudy.person_id == person_id).limit(1)):
        return
    settings = session_settings(session)
    settings.tmp_dir.mkdir(parents=True, exist_ok=True)
    source = settings.tmp_dir / f"imaging-demo-{new_id()[:8]}"
    try:
        generate_study(
            source / "cd",
            seed="demo-jonas",
            study_date=today - datetime.timedelta(days=120),
            size=128,
            slices=20,
            description="MRT Schädel (Demo)",
        )
        import_paths(session, person, settings, [source / "cd"])
    finally:
        shutil.rmtree(source, ignore_errors=True)
    log.info("Imaging demo study created")
