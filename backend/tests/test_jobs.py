from __future__ import annotations

from collections.abc import Callable

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.jobs.contract import JobContext, PermanentJobError
from app.core.jobs.models import Job
from app.core.jobs.service import enqueue
from app.plugins import Plugin
from tests.helpers import ORIGIN, PASSWORD

calls: list[str] = []


def flaky(ctx: JobContext) -> dict:
    calls.append(f"flaky:{ctx.attempt}")
    if ctx.attempt < 2:
        raise RuntimeError("temporary")
    return {"ok": True}


def broken(ctx: JobContext) -> None:
    raise PermanentJobError("corrupt input")


def test_retry_backoff_and_permanent_failure(make_app, run_jobs: Callable[[FastAPI], int]) -> None:
    calls.clear()
    app = make_app(
        extra_plugins=[Plugin(name="jobtest", job_handlers={"jobtest.flaky": flaky, "jobtest.broken": broken})]
    )
    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        client.post("/api/v1/auth/setup", json={"username": "admin", "password": PASSWORD})
        with app.state.db.session() as session:
            flaky_id = enqueue(session, "jobtest.flaky", {"x": 1}).id
            broken_id = enqueue(session, "jobtest.broken").id
            unknown_id = enqueue(session, "jobtest.unknown").id
            session.commit()
        run_jobs(app)
        with app.state.db.session() as session:
            flaky_job = session.get(Job, flaky_id)
            assert flaky_job is not None and flaky_job.status == "queued" and flaky_job.run_after is not None
            flaky_job.run_after = None  # skip the backoff wait
            session.commit()
        run_jobs(app)
        jobs = {j["id"]: j for j in client.get("/api/v1/jobs").json()["items"]}
        assert jobs[flaky_id]["status"] == "done" and jobs[flaky_id]["result"] == {"ok": True}
        assert jobs[broken_id]["status"] == "failed" and jobs[broken_id]["attempts"] == 1
        assert jobs[unknown_id]["status"] == "failed"
        assert calls == ["flaky:1", "flaky:2"]
        retried = client.post(f"/api/v1/jobs/{broken_id}/retry").json()
        assert retried["status"] == "queued" and retried["attempts"] == 0


def test_enqueue_dedupe(app: FastAPI, client: TestClient) -> None:
    with app.state.db.session() as session:
        first = enqueue(session, "documents.process", target=("document", "abc"), dedupe=True)
        second = enqueue(session, "documents.process", target=("document", "abc"), dedupe=True)
        assert first.id == second.id
