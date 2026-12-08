"""Synthetic records for the demo family. Waveforms and printouts are technical test signals, not medical traces."""

import io
from datetime import date, timedelta
from math import sin

import numpy as np
from PIL import Image
from sqlalchemy.orm import Session

from app.core.documents.service import store_document
from app.core.links.api import create_link
from app.core.persons.models import Person
from app.modules.ecg import synthetic
from app.modules.ecg.digitize import ALGORITHM, DigitizeParams, digitize
from app.modules.ecg.models import EcgComment, EcgExam
from app.modules.ecg.smartwatch import parse_apple_csv
from app.modules.ecg.traces import new_trace


def seed_demo(session: Session, persons: dict[str, str], today: date) -> None:
    if person_id := persons.get("mara"):
        session.add_all(
            [
                EcgExam(
                    person_id=person_id,
                    kind="resting",
                    title="Ruhe-EKG (Demo)",
                    performed_on=today - timedelta(days=180),
                    heart_rate_bpm=70,
                    pr_ms=155,
                    qrs_ms=91,
                    qt_ms=380,
                    qtc_ms=410,
                    axis_deg=35,
                    recorded_by="Fiktive Praxis",
                ),
                EcgExam(
                    person_id=person_id,
                    kind="resting",
                    title="Kontroll-EKG (Demo)",
                    performed_on=today - timedelta(days=20),
                    heart_rate_bpm=74,
                    pr_ms=160,
                    qrs_ms=92,
                    qt_ms=385,
                    qtc_ms=415,
                    axis_deg=37,
                    recorded_by="Fiktive Praxis",
                ),
            ]
        )
        values = [sin(i / 20) * 0.1 for i in range(1000)]
        csv = "time_ms,ECG_mV\n" + "".join(f"{i * 4},{v:.6f}\n" for i, v in enumerate(values))
        signal = EcgExam(
            person_id=person_id,
            kind="wearable",
            title="Digitales Testsignal (Demo)",
            performed_on=today - timedelta(days=5),
            recorded_by="Synthetisches Testsignal",
            findings="Fiktive Daten zur Demonstration der Kurvenansicht, keine echte EKG-Aufzeichnung.",
            waveform_csv=csv,
            waveform_filename="demo-testsignal.csv",
            waveform_sample_count=1000,
        )
        session.add(signal)
        session.flush()
        new_trace(
            session,
            signal,
            source="csv",
            label="demo-testsignal.csv",
            fs=250.0,
            leads={"ECG": np.round(np.array(values), 6)},
            params={"format": "ga-csv-v1", "t0Ms": 0},
            source_meta={"filename": "demo-testsignal.csv"},
        )
        _smartwatch(session, person_id, today)
    if person_id := persons.get("jonas"):
        holter = EcgExam(
            person_id=person_id,
            kind="holter",
            title="Langzeit-EKG (Demo)",
            performed_on=today - timedelta(days=90),
            duration_minutes=1440,
            heart_rate_bpm=68,
            recorded_by="Fiktive Praxis",
        )
        session.add(holter)
        session.flush()
        _holter_printout(session, holter)


def _smartwatch(session: Session, person_id: str, today: date) -> None:
    """A wearable ECG from a fictional Apple Health export (30 s, 512 Hz, synthetic)."""
    ecg = synthetic.synthetic_ecg(30, 512, 66, hrv_ms=25, noise_mv=0.01, seed=7)
    parsed = parse_apple_csv(synthetic.apple_health_csv(ecg.values, lang="de"))
    exam = EcgExam(
        person_id=person_id,
        kind="wearable",
        title="Smartwatch-EKG (Demo)",
        performed_on=today - timedelta(days=2),
        recorded_by="Fiktive Uhr",
        duration_minutes=0.5,
    )
    session.add(exam)
    session.flush()
    meta = {key: value for key, value in parsed.meta.items() if value} | {"device": "Fiktive Uhr"}
    new_trace(
        session,
        exam,
        source="smartwatch",
        label="Fiktive Uhr",
        fs=parsed.fs,
        leads={parsed.lead: np.array(parsed.values_mv)},
        params={"format": "apple_health_csv", "rawUnit": parsed.raw_unit},
        source_meta=meta | {"filename": "ecg-demo.csv"},
    )


def _holter_printout(session: Session, exam: EcgExam) -> None:
    """A synthetic Holter printout (three leads on pink paper, handwriting) stored as document, linked and
    reconstructed - so the side-by-side view and the KI-Auswahl can be tried without a real printout."""
    person = session.get(Person, exam.person_id)
    if person is None:
        return
    leads = [
        synthetic.synthetic_ecg(10, 500, 72, hrv_ms=20, seed=i, amplitude=a).values for i, a in enumerate((1, 0.7, 1.2))
    ]
    printed, _layout = synthetic.strip_image(leads, 500, noise=4, shading=0.12, seed=11)
    buffer = io.BytesIO()
    printed.save(buffer, "JPEG", quality=88)  # like a phone photo of the printout
    image = Image.open(io.BytesIO(buffer.getvalue()))
    stored = store_document(
        session,
        person,
        buffer.getvalue(),
        filename="langzeit-ekg-ausdruck-demo.jpg",
        kind="other",
        title="Langzeit-EKG Ausdruck (Demo)",
        document_date=exam.performed_on,
    )
    session.flush()
    document = stored.document
    create_link(
        session,
        from_type="ecg_exam",
        from_id=exam.id,
        to_type="document",
        to_id=document.id,
        relation="report",
        person_id=exam.person_id,
    )
    params = DigitizeParams()
    result, scale = digitize(image, params)
    trace = new_trace(
        session,
        exam,
        source="digitized",
        label="Streifen 14:32 (Demo)",
        fs=result.fs,
        leads={name: lead.values for name, lead in zip(("I", "II", "III"), result.leads, strict=False)},
        document_id=document.id,
        page_no=1,
        crop={"x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0},
        params=result.params(params, scale),
        algorithm=ALGORITHM,
        quality=round(result.quality, 3),
    )
    session.flush()
    session.add_all(
        [
            EcgComment(
                person_id=exam.person_id,
                exam_id=exam.id,
                target="page",
                document_id=document.id,
                page_no=1,
                shape={"kind": "rect", "x": 0.18, "y": 0.02, "w": 0.2, "h": 0.1},
                level="question",
                tags=["Arzttermin"],
                text="Was bedeutet die handschriftliche Notiz am oberen Rand? (Demo)",
            ),
            EcgComment(
                person_id=exam.person_id,
                exam_id=exam.id,
                target="trace",
                trace_id=trace.id,
                lead="II",
                from_ms=2000,
                to_ms=4000,
                level="interesting",
                text="Hier habe ich Herzklopfen notiert. (Demo)",
            ),
        ]
    )
