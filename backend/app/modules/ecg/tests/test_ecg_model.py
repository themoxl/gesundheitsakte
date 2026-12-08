"""Exercise persisted records and providers without a running HTTP server (synthetic data only)."""

from datetime import date
from io import BytesIO

import pytest
from fastapi import UploadFile

from app.config import Settings
from app.core.auth.models import PersonAccess, User
from app.core.documents.models import Document
from app.core.persons.models import Person
from app.core.thea.contract import ResolvedTheaContext, TheaContext
from app.db import Database
from app.errors import ApiError
from app.modules.ecg import api
from app.modules.ecg.demo import seed_demo
from app.modules.ecg.providers import EcgSearch, EcgSummary, EcgThea, EcgTimeline, ecg_export
from app.modules.ecg.schemas import EcgCreate, EcgReportLink, EcgWrite
from app.modules.ecg.waveform import parse_waveform
from app.plugins import Registry

CSV = b"time_ms,I_mV,II_mV\r\n0,0.12,0\r\n2,-0.01,0.3\r\n4,0.03,-0.2\r\n"


@pytest.mark.parametrize(
    "bad",
    [
        "time_ms,I\n0,1\n2,1",
        "time_ms,I_mV\n0,1\n0,2",
        "time_ms,I_mV\n0,1\n2,nan",
        "time_ms,I_mV\n0,1",
        "time_ms,I_mV,I_mV\n0,1,1\n2,1,1",
    ],
)
def test_invalid_csv(bad: str) -> None:
    with pytest.raises(ApiError, match="invalid_ecg_csv"):
        parse_waveform(bad)


def test_persistence_and_providers(settings: Settings) -> None:
    db = Database.for_settings(settings, registry=Registry.discover())
    try:
        with db.session() as session:
            person = Person(display_name="Demo Person", slug="demo-person")
            other = Person(display_name="Other Person", slug="other-person")
            admin = User(username="demo", password_hash="not-a-login", role="admin")
            reader = User(username="reader", password_hash="not-a-login", role="member")
            session.add_all([person, other, admin, reader])
            session.commit()
            seed_demo(session, {"mara": person.id}, date(2026, 12, 4))
            session.commit()
            exam = api.create_exam(
                EcgCreate(
                    person_id=person.id,
                    title="Demo ECG",
                    kind="resting",
                    performed_on=date(2026, 12, 4),
                    heart_rate_bpm=70,
                ),
                admin,
                session,
            )
            assert api.list_exams(person, session, limit=200, offset=0).total == 5
            assert exam.qtc_ms is None
            with pytest.raises(ApiError) as denied:
                api.get_exam(exam.id, reader, session)
            assert denied.value.status_code == 403
            session.add(PersonAccess(user_id=reader.id, person_id=person.id, level="read"))
            session.commit()
            assert api.get_exam(exam.id, reader, session).id == exam.id
            with pytest.raises(ApiError) as denied_write:
                api.upload_waveform(exam.id, reader, session, UploadFile(BytesIO(CSV), filename="demo.csv"))
            assert denied_write.value.status_code == 403
            uploaded = api.upload_waveform(exam.id, admin, session, UploadFile(BytesIO(CSV), filename="demo.csv"))
            assert uploaded.waveform_sample_count == 3
            assert api.get_waveform(exam.id, admin, session).leads["I"] == [0.12, -0.01, 0.03]
            assert api.download_waveform(exam.id, reader, session).body == CSV
            with pytest.raises(ApiError) as overwrite:
                api.upload_waveform(exam.id, admin, session, UploadFile(BytesIO(CSV), filename="new.csv"))
            assert overwrite.value.code == "ecg_waveform_exists"
            doc = Document(
                person_id=person.id,
                title="Synthetic report",
                file_path="test.pdf",
                sha256="1" * 64,
                mime="application/pdf",
            )
            foreign = Document(
                person_id=other.id,
                title="Foreign report",
                file_path="other.pdf",
                sha256="2" * 64,
                mime="application/pdf",
            )
            session.add_all([doc, foreign])
            session.commit()
            with pytest.raises(ApiError) as wrong:
                api.link_report(exam.id, EcgReportLink(document_id=foreign.id), admin, session)
            assert wrong.value.code == "invalid_document"
            assert api.link_report(exam.id, EcgReportLink(document_id=doc.id), admin, session).reports[0].id == doc.id
            updated = api.update_exam(
                exam.id,
                EcgWrite(
                    title="Demo ECG updated",
                    kind="resting",
                    performed_on=exam.performed_on,
                    heart_rate_bpm=71,
                    findings="First line.\nSecond line.",
                ),
                admin,
                session,
            )
            assert updated.waveform_sample_count == 3 and updated.findings == "First line.\nSecond line."
            ctx = ResolvedTheaContext(
                ctx=TheaContext(module="ecg", screen="list"), user=admin, person=person, person_ids=[person.id]
            )
            assert EcgThea().statements(ctx, session)[0].sources[0].ref.id == exam.id
            assert any(fact.value == "71" and fact.unit == "bpm" for fact in EcgThea().facts(ctx, session))
            assert any(
                event.ref and event.ref.id == exam.id for event in EcgTimeline().events(session, person.id, None, None)
            )
            assert EcgSearch().search(session, "Demo ECG updated", person.id)[0].id == exam.id
            assert EcgSummary().sections(session, person.id, "doctor_visit")[0].key == "ecg"
            assert any(row["waveform_csv"] == CSV.decode() for row in ecg_export.export(session, person.id)["ecg_exam"])
            api.delete_exam(exam.id, admin, session)
            assert session.get(Document, doc.id) is not None
            assert api.list_exams(person, session, limit=200, offset=0).total == 4
    finally:
        db.dispose()
