"""Reminders: sync (all persons, job, startup schedule), views/counts, manual reminders with repeat, snooze,
iCal feed with calendar tokens, Apprise channels and digest, Thea, demo."""

from __future__ import annotations

import base64
import datetime as dt
from collections.abc import Callable, Iterator
from datetime import timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings
from app.core.jobs.models import Job
from app.core.reminders import notify
from app.core.reminders.contract import ReminderSpec
from app.core.reminders.demo import seed_demo
from app.core.reminders.models import Reminder
from app.core.reminders.service import DIGEST_JOB, SYNC_JOB, schedule_on_startup
from app.db import utcnow
from app.plugins import Plugin
from tests.helpers import ORIGIN, PASSWORD, create_person, other_connection_can_write

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning:apprise.*")


class SpecProvider:
    module = "testrem"

    def __init__(self) -> None:
        self.specs: dict[str, list[ReminderSpec]] = {}

    def generate(self, session, person_id: str) -> list[ReminderSpec]:
        return list(self.specs.get(person_id, []))


@pytest.fixture
def provider() -> SpecProvider:
    return SpecProvider()


@pytest.fixture
def rem_app(make_app, provider: SpecProvider) -> FastAPI:
    return make_app(extra_plugins=[Plugin(name="testrem", reminder_providers=[provider])])


@pytest.fixture
def rclient(rem_app: FastAPI) -> Iterator[TestClient]:
    with TestClient(rem_app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        assert client.post("/api/v1/auth/setup", json={"username": "admin", "password": PASSWORD}).status_code == 201
        yield client


def _at(days: float) -> dt.datetime:
    return utcnow() + timedelta(days=days)


def _manual(client: TestClient, person_id: str, title: str, days: float, **extra: object) -> dict:
    body = {"personId": person_id, "title": title, "dueAt": _at(days).isoformat(), **extra}
    response = client.post("/api/v1/reminders", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_sync_all_creates_updates_and_dismisses(rclient: TestClient, rem_app: FastAPI, provider: SpecProvider) -> None:
    anna = create_person(rclient, "Anna Beispiel")
    ben = create_person(rclient, "Ben Beispiel")
    provider.specs[anna["id"]] = [ReminderSpec(key="k1", title="Vorsorge A", due_at=_at(3))]
    provider.specs[ben["id"]] = [ReminderSpec(key="k2", title="Vorsorge B", due_at=_at(-2))]
    result = rclient.post("/api/v1/reminders/sync-all").json()
    assert result == {"persons": 2, "created": 2}
    provider.specs[anna["id"]] = [ReminderSpec(key="k1", title="Vorsorge A neu", due_at=_at(5))]
    provider.specs[ben["id"]] = []
    assert rclient.post("/api/v1/reminders/sync-all").json()["created"] == 0
    rows = {r["key"]: r for r in rclient.get("/api/v1/reminders", params={"view": "all"}).json()["items"]}
    assert rows["k1"]["title"] == "Vorsorge A neu" and rows["k1"]["status"] == "open"
    assert rows["k2"]["status"] == "dismissed"


def test_startup_schedules_sync_job_and_job_reschedules(
    rclient: TestClient, rem_app: FastAPI, provider: SpecProvider, run_jobs: Callable[[FastAPI], int]
) -> None:
    anna = create_person(rclient, "Anna Beispiel")
    provider.specs[anna["id"]] = [ReminderSpec(key="k1", title="Vorsorge", due_at=_at(3))]
    with rem_app.state.db.session() as session:
        # tests run without worker thread, so the startup hook skipped scheduling - do what it does with a worker
        assert session.scalar(select(Job).where(Job.type == SYNC_JOB)) is None
        schedule_on_startup(session)
        jobs = session.scalars(select(Job).where(Job.type == SYNC_JOB, Job.status == "queued")).all()
        assert len(jobs) == 1 and jobs[0].run_after is not None and jobs[0].run_after > utcnow()
        jobs[0].run_after = utcnow() - timedelta(seconds=1)
        session.commit()
    assert run_jobs(rem_app) == 1
    assert rclient.get("/api/v1/reminders").json()["total"] == 1
    with rem_app.state.db.session() as session:
        queued = session.scalars(select(Job).where(Job.type == SYNC_JOB, Job.status == "queued")).all()
        assert len(queued) == 1 and queued[0].run_after > utcnow() + timedelta(hours=1)
    settings = rclient.get("/api/v1/reminders/notify-settings").json()
    assert settings["lastSync"]["created"] == 1 and settings["nextSync"] is not None


def test_views_counts_and_actions(admin_client: TestClient, person: dict) -> None:
    pid = person["id"]
    overdue = _manual(admin_client, pid, "Überfällig", -2)
    soon = _manual(admin_client, pid, "Bald", 3)
    later = _manual(admin_client, pid, "Später", 60)
    counts = admin_client.get("/api/v1/reminders/counts", params={"person_id": pid}).json()
    assert counts == {"open": 3, "dueSoon": 1, "overdue": 1, "snoozed": 0, "done": 0, "dismissed": 0, "dueSoonDays": 14}

    def view(name: str) -> list[str]:
        items = admin_client.get("/api/v1/reminders", params={"person_id": pid, "view": name}).json()["items"]
        return [r["title"] for r in items]

    assert view("overdue") == ["Überfällig"] and view("due_soon") == ["Bald"]
    snooze = admin_client.post(
        f"/api/v1/reminders/{soon['id']}/status", json={"status": "snoozed", "snoozedUntil": _at(7).isoformat()}
    )
    assert snooze.status_code == 200 and snooze.json()["status"] == "snoozed"
    past = admin_client.post(
        f"/api/v1/reminders/{later['id']}/status", json={"status": "snoozed", "snoozedUntil": _at(-1).isoformat()}
    )
    assert past.status_code == 400 and past.json()["detail"]["code"] == "snoozed_until_past"
    assert admin_client.post(f"/api/v1/reminders/{later['id']}/status", json={"status": "snoozed"}).status_code == 400
    admin_client.post(f"/api/v1/reminders/{overdue['id']}/status", json={"status": "done"})
    admin_client.post(f"/api/v1/reminders/{later['id']}/status", json={"status": "dismissed"})
    assert view("snoozed") == ["Bald"] and view("done") == ["Überfällig"] and view("dismissed") == ["Später"]
    reopened = admin_client.post(f"/api/v1/reminders/{overdue['id']}/status", json={"status": "open"}).json()
    assert reopened["status"] == "open" and reopened["doneAt"] is None


def test_snoozed_wakes_up(admin_client: TestClient, person: dict, app: FastAPI) -> None:
    reminder = _manual(admin_client, person["id"], "Schläft", -1)
    with app.state.db.session() as session:
        row = session.get(Reminder, reminder["id"])
        assert row is not None
        row.status, row.snoozed_until = "snoozed", utcnow() - timedelta(minutes=1)
        session.commit()
    items = admin_client.get("/api/v1/reminders", params={"view": "overdue"}).json()["items"]
    assert [r["id"] for r in items] == [reminder["id"]]


def test_manual_repeat_and_edit_rules(rclient: TestClient, provider: SpecProvider) -> None:
    anna = create_person(rclient, "Anna Beispiel")
    bad = rclient.post(
        "/api/v1/reminders",
        json={"personId": anna["id"], "title": "x", "dueAt": _at(1).isoformat(), "rrule": "FREQ=SOMETIMES"},
    )
    assert bad.status_code == 400 and bad.json()["detail"]["code"] == "invalid_rrule"
    repeating = _manual(rclient, anna["id"], "Halbjährliche Kontrolle", 1, rrule="RRULE:FREQ=MONTHLY;INTERVAL=6")
    assert repeating["rrule"] == "FREQ=MONTHLY;INTERVAL=6" and repeating["origin"] == "manual"
    done = rclient.post(f"/api/v1/reminders/{repeating['id']}/status", json={"status": "done"}).json()
    assert done["status"] == "done" and done["next"]["title"] == "Halbjährliche Kontrolle"
    gap = dt.datetime.fromisoformat(done["next"]["dueAt"]) - dt.datetime.fromisoformat(repeating["dueAt"])
    assert 180 <= gap.days <= 185
    edited = rclient.patch(f"/api/v1/reminders/{done['next']['id']}", json={"title": "Kontrolle", "rrule": None})
    assert edited.json()["title"] == "Kontrolle" and edited.json()["rrule"] is None

    provider.specs[anna["id"]] = [ReminderSpec(key="g", title="Generiert", due_at=_at(2))]
    rclient.post("/api/v1/reminders/sync", params={"person_id": anna["id"]})
    generated = next(r for r in rclient.get("/api/v1/reminders").json()["items"] if r["origin"] == "generated")
    assert rclient.patch(f"/api/v1/reminders/{generated['id']}", json={"title": "x"}).status_code == 400
    assert rclient.delete(f"/api/v1/reminders/{generated['id']}").status_code == 400
    assert rclient.delete(f"/api/v1/reminders/{done['next']['id']}").status_code == 204


def test_manual_target_must_match_person(admin_client: TestClient, person: dict) -> None:
    other = create_person(admin_client, "Ben Beispiel")
    response = admin_client.post(
        "/api/v1/reminders",
        json={
            "personId": person["id"],
            "title": "Falsche Person",
            "dueAt": _at(1).isoformat(),
            "target": {"type": "person", "id": other["id"]},
        },
    )
    assert response.status_code == 400 and response.json()["detail"]["code"] == "cross_person_target"


def test_member_access(admin_client: TestClient, member_client: TestClient, person: dict, grant) -> None:
    reminder = _manual(admin_client, person["id"], "Geheim", 1)
    assert member_client.get(f"/api/v1/reminders/{reminder['id']}").status_code == 403
    assert member_client.get("/api/v1/reminders").json()["total"] == 0
    assert member_client.get("/api/v1/reminders/counts", params={"person_id": person["id"]}).status_code == 403
    assert member_client.get("/api/v1/reminders/notify-settings").status_code == 403
    assert member_client.get("/api/v1/reminders/channels").status_code == 403
    grant(person["id"], "read")
    assert member_client.get("/api/v1/reminders").json()["total"] == 1
    assert member_client.post(f"/api/v1/reminders/{reminder['id']}/status", json={"status": "done"}).status_code == 403
    assert member_client.post("/api/v1/reminders/sync-all").json() == {"persons": 0, "created": 0}


# --- iCal --------------------------------------------------------------------------------------------
def test_calendar_feed_with_token(admin_client: TestClient, person: dict, app: FastAPI) -> None:
    _manual(admin_client, person["id"], "Impftermin vereinbaren", 4, details="Nur intern")
    done = _manual(admin_client, person["id"], "Erledigt", 2)
    admin_client.post(f"/api/v1/reminders/{done['id']}/status", json={"status": "done"})
    created = admin_client.post("/api/v1/reminders/calendar-tokens", json={"name": "Handy"}).json()
    assert created["token"].startswith("ga_") and created["feedPath"] == "/api/v1/reminders/calendar.ics"
    raw = created["token"]

    assert admin_client.get("/api/v1/reminders/calendar.ics").status_code in (401,)  # cookie alone is not enough
    anonymous = TestClient(app, base_url=ORIGIN)
    unauth = anonymous.get("/api/v1/reminders/calendar.ics")
    assert unauth.status_code == 401 and unauth.headers["www-authenticate"].startswith("Basic")
    bearer = anonymous.get("/api/v1/reminders/calendar.ics", headers={"Authorization": f"Bearer {raw}"})
    assert bearer.status_code == 200 and bearer.headers["content-type"].startswith("text/calendar")
    body = bearer.text
    assert "BEGIN:VCALENDAR" in body and "SUMMARY:Anna Beispiel: Impftermin vereinbaren" in body
    assert "Erledigt" not in body and "Nur intern" not in body and "DTSTART;VALUE=DATE:" in body
    basic = base64.b64encode(f"kalender:{raw}".encode()).decode()
    assert (
        anonymous.get("/api/v1/reminders/calendar.ics", headers={"Authorization": f"Basic {basic}"}).status_code == 200
    )
    assert anonymous.get("/api/v1/reminders/calendar.ics", params={"token": raw}).status_code == 200
    assert anonymous.get("/api/v1/reminders/calendar.ics", params={"token": "ga_falsch"}).status_code == 401

    admin_client.put("/api/v1/reminders/notify-settings", json={"icalPersonNames": False, "icalDetails": True})
    body = anonymous.get("/api/v1/reminders/calendar.ics", params={"token": raw}).text
    assert "SUMMARY:Impftermin vereinbaren" in body and "DESCRIPTION:Nur intern" in body
    tokens = admin_client.get("/api/v1/reminders/calendar-tokens").json()
    assert tokens[0]["lastUsedAt"] is not None
    admin_client.delete(f"/api/v1/auth/tokens/{tokens[0]['id']}")
    assert anonymous.get("/api/v1/reminders/calendar.ics", params={"token": raw}).status_code == 401


def test_calendar_scope_and_member_tokens(
    admin_client: TestClient, member_client: TestClient, person: dict, grant, app: FastAPI
) -> None:
    other = create_person(admin_client, "Ben Beispiel")
    _manual(admin_client, person["id"], "Anna Termin", 1)
    _manual(admin_client, other["id"], "Ben Termin", 1)
    ingest = admin_client.post("/api/v1/auth/tokens", json={"name": "ingest", "scopes": ["ingest"]}).json()["token"]
    anonymous = TestClient(app, base_url=ORIGIN)
    assert anonymous.get("/api/v1/reminders/calendar.ics", params={"token": ingest}).status_code == 403

    assert member_client.post("/api/v1/reminders/calendar-tokens", json={}).status_code == 400
    assert member_client.post("/api/v1/reminders/calendar-tokens", json={"personId": person["id"]}).status_code == 403
    grant(person["id"], "read")
    token = member_client.post("/api/v1/reminders/calendar-tokens", json={"personId": person["id"]}).json()["token"]
    body = anonymous.get("/api/v1/reminders/calendar.ics", params={"token": token}).text
    assert "Anna Termin" in body and "Ben Termin" not in body
    assert len(member_client.get("/api/v1/reminders/calendar-tokens").json()) == 1
    # revoking the member's access disables the token
    users = admin_client.get("/api/v1/auth/users").json()["items"]
    member = next(u for u in users if u["username"] == "mitglied")
    admin_client.put(f"/api/v1/auth/users/{member['id']}/access", json=[])
    assert anonymous.get("/api/v1/reminders/calendar.ics", params={"token": token}).status_code == 403


# --- Apprise -------------------------------------------------------------------------------------------
@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[tuple[list[str], str, str]]:
    calls: list[tuple[list[str], str, str]] = []

    def fake_send(urls: list[str], title: str, body: str) -> None:
        if any("fail" in u for u in urls):
            raise notify.NotifyError("the notification service did not accept the message")
        calls.append((urls, title, body))

    monkeypatch.setattr(notify, "send_apprise", fake_send)
    return calls


def test_channels_and_digest(admin_client: TestClient, person: dict, sent, app: FastAPI) -> None:
    bad = admin_client.post("/api/v1/reminders/channels", json={"url": "keinschema"})
    assert bad.status_code == 400 and bad.json()["detail"]["code"] == "invalid_apprise_url"
    channel = admin_client.post(
        "/api/v1/reminders/channels", json={"label": "Handy", "url": "ntfys://ntfy.sh/geheimthema"}
    )
    assert channel.status_code == 201
    data = channel.json()
    assert data["urlMasked"] == "ntfys://•••" and "geheim" not in channel.text

    test = admin_client.post(f"/api/v1/reminders/channels/{data['id']}/test").json()
    assert test["sent"] is True and sent[-1][1] == "Gesundheitsakte: Testnachricht"

    nothing = admin_client.get("/api/v1/reminders/digest/preview").json()
    assert nothing["count"] == 0
    _manual(admin_client, person["id"], "Kontrolltermin", -1, details="Detailtext privat")
    _manual(admin_client, person["id"], "Rezept holen", 2)
    preview = admin_client.get("/api/v1/reminders/digest/preview").json()
    assert preview["count"] == 2 and preview["title"] == "Gesundheitsakte: 2 Erinnerungen fällig"
    assert "Anna Beispiel: Kontrolltermin (fällig seit" in preview["body"] and "Detailtext" not in preview["body"]
    admin_client.put("/api/v1/reminders/notify-settings", json={"digestDetails": True})
    assert "Detailtext privat" in admin_client.get("/api/v1/reminders/digest/preview").json()["body"]

    result = admin_client.post("/api/v1/reminders/digest/send").json()
    assert result == {"sent": True, "count": 2, "reason": None, "error": None}
    assert sent[-1][0] == ["ntfys://ntfy.sh/geheimthema"]

    failing = admin_client.post("/api/v1/reminders/channels", json={"url": "json://localhost/fail"}).json()
    admin_client.patch(f"/api/v1/reminders/channels/{data['id']}", json={"enabled": False})
    failed = admin_client.post(f"/api/v1/reminders/channels/{failing['id']}/test").json()
    assert failed["sent"] is False and "fail" not in (failed["error"] or "")
    channels = admin_client.get("/api/v1/reminders/channels").json()
    assert next(c for c in channels if c["id"] == failing["id"])["lastError"]
    assert admin_client.delete(f"/api/v1/reminders/channels/{failing['id']}").status_code == 204

    # channel URLs are never exported
    bundle = admin_client.get("/api/v1/export").json()
    assert "geheimthema" not in str(bundle)


def test_digest_job_schedule(admin_client: TestClient, person: dict, app: FastAPI, sent, run_jobs) -> None:
    settings = admin_client.put(
        "/api/v1/reminders/notify-settings", json={"digestEnabled": True, "digestHour": 6}
    ).json()
    assert settings["digestEnabled"] and settings["nextDigest"] is not None
    admin_client.post("/api/v1/reminders/channels", json={"url": "ntfys://ntfy.sh/thema"})
    _manual(admin_client, person["id"], "Fällig", -1)
    with app.state.db.session() as session:
        job = session.scalar(select(Job).where(Job.type == DIGEST_JOB, Job.status == "queued"))
        assert job is not None
        job.run_after = utcnow() - timedelta(seconds=1)
        session.commit()
    run_jobs(app)
    assert len(sent) == 1 and "Fällig" in sent[0][2]
    with app.state.db.session() as session:
        assert len(session.scalars(select(Job).where(Job.type == DIGEST_JOB, Job.status == "queued")).all()) == 1
    off = admin_client.put("/api/v1/reminders/notify-settings", json={"digestEnabled": False}).json()
    assert off["nextDigest"] is None


def test_digest_sends_hold_no_write_lock(
    admin_client: TestClient, person: dict, app: FastAPI, settings: Settings, run_jobs, monkeypatch
) -> None:
    """A woken snooze is written before the channels are contacted (no write lock across the network sends)."""
    admin_client.put("/api/v1/reminders/notify-settings", json={"digestEnabled": True, "digestHour": 6})
    admin_client.post("/api/v1/reminders/channels", json={"url": "ntfys://ntfy.sh/eins"})
    admin_client.post("/api/v1/reminders/channels", json={"url": "ntfys://ntfy.sh/zwei"})
    woken = _manual(admin_client, person["id"], "Fällig", -1)
    with app.state.db.session() as session:
        reminder = session.get(Reminder, woken["id"])
        assert reminder is not None
        reminder.status, reminder.snoozed_until = "snoozed", utcnow() - timedelta(minutes=5)  # snooze just ended
        job = session.scalar(select(Job).where(Job.type == DIGEST_JOB, Job.status == "queued"))
        assert job is not None
        job.run_after = utcnow() - timedelta(seconds=1)
        session.commit()
    could_write: list[bool] = []

    def fake_send(urls: list[str], title: str, body: str) -> None:
        could_write.append(other_connection_can_write(settings.db_path))

    monkeypatch.setattr(notify, "send_apprise", fake_send)
    run_jobs(app)
    assert could_write == [True, True]
    with app.state.db.session() as session:
        reminder = session.get(Reminder, woken["id"])
        assert reminder is not None and reminder.status == "open"


# --- Thea / demo -----------------------------------------------------------------------------------
def test_thea_reminders(admin_client: TestClient, person: dict) -> None:
    def statements(**ctx: object) -> list[dict]:
        response = admin_client.post("/api/v1/thea/statements", json={"module": "reminders", "screen": "list", **ctx})
        return response.json()["statements"]

    assert statements(personId=person["id"])[0]["text"] == "Keine offenen Erinnerungen."
    late = _manual(admin_client, person["id"], "Kontrolle", -3)
    _manual(admin_client, person["id"], "Rezept", 2)
    result = statements(personId=person["id"])
    overdue = next(s for s in result if s["tone"] == "beachten")
    assert overdue["kind"] == "erinnerung" and overdue["sources"][0]["ref"]["id"] == late["id"]
    assert all(s["sources"] for s in result if s["kind"] == "erinnerung")
    family = statements()
    assert family and all(s["kind"] == "hinweis" and not s["sources"] for s in family)


def test_demo_seed(app: FastAPI, admin_client: TestClient) -> None:
    mara = create_person(admin_client, "Mara Beispiel")
    with app.state.db.session() as session:
        seed_demo(session, {"mara": mara["id"]}, dt.date(2026, 12, 3))
        seed_demo(session, {}, dt.date(2026, 12, 3))
        session.commit()
        assert session.query(Reminder).count() == 2
