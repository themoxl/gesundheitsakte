"""Revision f5e24c57856f copies existing CSV waveforms into ``ecg_trace``; its downgrade drops the new tables while
the original CSV stays on the exam (no data that existed before is lost)."""

from __future__ import annotations

from alembic import command
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select, text

from app.initdb import alembic_config
from app.modules.ecg.models import EcgTrace

BEFORE = "09f8c1f250c9"
CSV = b"time_ms,I_mV,II_mV\n0,0.1,0\n4,0.2,-0.1\n8,0.3,0.05\n"


def test_csv_waveforms_become_traces_and_survive_downgrade(
    admin_client: TestClient, app: FastAPI, person: dict
) -> None:
    exam = admin_client.post(
        "/api/v1/ecg", json={"personId": person["id"], "title": "CSV", "kind": "resting", "performedOn": "2026-01-01"}
    ).json()
    response = admin_client.put(f"/api/v1/ecg/{exam['id']}/waveform", files={"file": ("alt.csv", CSV, "text/csv")})
    assert response.status_code == 200
    admin_client.post(f"/api/v1/ecg/{exam['id']}/comments", json={"text": "wird mit der Tabelle entfernt"})

    db = app.state.db
    config = alembic_config(db)
    command.downgrade(config, BEFORE)
    with db.engine.connect() as connection:
        tables = inspect(connection).get_table_names()
        assert "ecg_trace" not in tables and "ecg_comment" not in tables
        kept = connection.execute(text("SELECT waveform_csv FROM ecg_exam WHERE id = :id"), {"id": exam["id"]})
        assert kept.scalar_one() == CSV.decode()
    command.upgrade(config, "head")

    with db.session() as session:
        [trace] = list(session.scalars(select(EcgTrace).where(EcgTrace.exam_id == exam["id"])))
        assert trace.source == "csv" and trace.label == "alt.csv" and trace.person_id == person["id"]
        assert trace.leads == ["I", "II"] and trace.sample_count == 3 and trace.duration_ms == 8
        assert trace.data["timeMs"] == [0, 4, 8] and trace.data["leads"]["II"] == [0, -0.1, 0.05]
        assert trace.analysis is None  # computed lazily on first use
    analysis = admin_client.get(f"/api/v1/ecg/traces/{trace.id}/analysis").json()
    assert analysis["leads"][0]["beats"] == 0 and analysis["leads"][0]["coverage"] == 0
    data = admin_client.get(f"/api/v1/ecg/traces/{trace.id}/data").json()
    assert data["timeMs"] == [0, 4, 8] and data["leads"]["I"] == [0.1, 0.2, 0.3]
    assert admin_client.get(f"/api/v1/ecg/{exam['id']}/waveform/file").content == CSV
