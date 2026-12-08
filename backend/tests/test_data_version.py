"""``person.data_version`` and the household counter (Thea cache keys, thea.md §6)."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.jobs.models import Job
from app.core.jobs.service import enqueue
from app.core.notes.models import Note
from app.core.persons.models import Person, household_version


def _version(app: FastAPI, person_id: str) -> int:
    with app.state.db.session() as session:
        person = session.get(Person, person_id)
        assert person is not None
        return person.data_version


def test_person_rows_bump_but_jobs_do_not(admin_client: TestClient, app: FastAPI, person: dict) -> None:
    start = _version(app, person["id"])
    with app.state.db.session() as session:
        session.add(Note(person_id=person["id"], target_type="person", target_id=person["id"], text="synthetisch"))
        session.commit()
    after_note = _version(app, person["id"])
    assert after_note == start + 1
    with app.state.db.session() as session:
        job = enqueue(session, "documents.process", {}, person_id=person["id"])
        session.commit()
        job_row = session.get(Job, job.id)
        assert job_row is not None
        job_row.status = "done"
        session.commit()
    assert _version(app, person["id"]) == after_note  # job bookkeeping never invalidates Thea caches


def test_household_rows_bump_the_household_counter(admin_client: TestClient, app: FastAPI, person: dict) -> None:
    with app.state.db.session() as session:
        start = household_version(session)
    family_before = admin_client.post("/api/v1/thea/statements", json={"module": "home", "screen": "home"}).json()
    person_before = admin_client.post(
        "/api/v1/thea/statements", json={"module": "home", "screen": "home", "personId": person["id"]}
    ).json()
    with app.state.db.session() as session:
        note = Note(person_id=None, target_type="provider", target_id="p-household", text="synthetisch")
        session.add(note)
        session.commit()
        assert household_version(session) == start + 1
        note.text = "geändert"
        session.commit()
        assert household_version(session) == start + 2
    family_after = admin_client.post("/api/v1/thea/statements", json={"module": "home", "screen": "home"}).json()
    person_after = admin_client.post(
        "/api/v1/thea/statements", json={"module": "home", "screen": "home", "personId": person["id"]}
    ).json()
    assert family_after["dataVersion"] == family_before["dataVersion"] + 2
    assert person_after["dataVersion"] == person_before["dataVersion"] + 2
