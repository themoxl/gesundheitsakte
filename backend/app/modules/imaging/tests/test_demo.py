"""Demo seed: fictional synthetic study for ``jonas`` on a fresh DB; idempotent; missing key is a no-op."""

from __future__ import annotations

import datetime

from fastapi import FastAPI
from sqlalchemy import func, select

from app.core.persons.models import Person
from app.modules.imaging.demo import seed_demo
from app.modules.imaging.models import ImagingSeries, ImagingStudy


def test_seed_demo_imports_a_study_for_jonas(app: FastAPI, admin_client, settings) -> None:
    today = datetime.date(2026, 12, 3)
    with app.state.db.session() as session:
        jonas = Person(display_name="Jonas Beispiel", slug="jonas-beispiel")
        session.add(jonas)
        session.commit()
        seed_demo(session, {}, today)  # missing key -> nothing
        assert session.scalar(select(func.count()).select_from(ImagingStudy)) == 0
        seed_demo(session, {"jonas": jonas.id}, today)
        session.commit()
        study = session.scalar(select(ImagingStudy))
        assert study is not None and study.person_id == jonas.id
        assert study.study_date == today - datetime.timedelta(days=120)
        assert study.series_count == 3 and study.frame_count > 0
        seed_demo(session, {"jonas": jonas.id}, today)  # second call: unchanged
        session.commit()
        assert session.scalar(select(func.count()).select_from(ImagingStudy)) == 1
        series = session.scalars(select(ImagingSeries).where(ImagingSeries.is_image.is_(True))).all()
        assert {s.orientation for s in series} == {"axial", "sagittal", "coronal"}
    assert not any(settings.tmp_dir.glob("imaging-demo-*"))
