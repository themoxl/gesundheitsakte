"""Comment headings, saved AI answers (kind "ai", server signature, locked text) and AI image points ("KI setzt
Bildpunkte"): structured request, mapping back to slices, guard, fallback, and how AI comments show up in Thea,
search, export and the JSON backup. Synthetic study and a fake LLM endpoint only (no network, no real data)."""

from __future__ import annotations

import json
import math
from typing import Any

import httpx
from alembic import command
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.ai.models import AiEgress
from app.core.ai.tests.fakes import (
    FakeLLM,
    add_cloud_provider,
    add_local_provider,
    anthropic_reply,
    openai_reply,
    set_local_only,
)
from app.core.auth.models import User
from app.core.thea.contract import TheaContext
from app.core.thea.service import resolve_context
from app.initdb import alembic_config
from app.modules.imaging import ai
from app.modules.imaging.models import ImagingComment
from app.modules.imaging.providers import ImagingThea
from app.modules.imaging.tests.util import series_by_name

API = "/api/v1/imaging"
PREVIEW = f"{API}/ai/preview"
ASK = f"{API}/ai/ask"
BEFORE = "e2f8a05af65c"  # revision before imaging_comment.title / kind / ai_model


# --- helpers ------------------------------------------------------------------------------------------
def _preview_body(person: dict, imported: dict, **extra: Any) -> dict[str, Any]:
    t2, t1 = series_by_name(imported, "T2 tra"), series_by_name(imported, "T1 sag")
    return {
        "personId": person["id"],
        "studyId": imported["id"],
        "frames": [{"seriesId": t2["id"], "index": 4}, {"seriesId": t1["id"], "index": 1}],
        "question": "Was ist auf den Bildern zu sehen?",
        **extra,
    }


def _preview(client: TestClient, person: dict, imported: dict, **extra: Any) -> dict[str, Any]:
    response = client.post(PREVIEW, json=_preview_body(person, imported, **extra))
    assert response.status_code == 201, response.text
    return response.json()


def _ask(
    client: TestClient, person: dict, imported: dict, reply: Any, *, points: bool = False
) -> tuple[dict[str, Any], FakeLLM]:
    preview = _preview(client, person, imported, points=points)
    fake = FakeLLM(reply)
    with fake.installed():
        response = client.post(ASK, json={"previewId": preview["id"], "sha256": preview["sha256"]})
    assert response.status_code == 200, response.text
    return response.json(), fake


def _comment(client: TestClient, study_id: str, **body: Any) -> httpx.Response:
    return client.post(f"{API}/studies/{study_id}/comments", json=body)


def _ai_comment(client: TestClient, imported: dict, answer: dict[str, Any], **extra: Any) -> dict[str, Any]:
    body = {
        "scope": "study",
        "kind": "ai",
        "text": answer["text"],
        "aiModel": answer["aiModel"],
        "aiSignature": answer["signature"],
        **extra,
    }
    response = _comment(client, imported["id"], **body)
    assert response.status_code == 201, response.text
    return response.json()


POINTS_REPLY = {
    "answer": "Auf [B1] ist eine axiale Schicht mit hellen Rändern zu sehen.",
    "points": [
        {"image": 1, "x": 0.25, "y": 0.5, "title": "Seitenventrikel", "text": "Ein dunkler, länglicher Bereich."},
        {"image": 2, "x": 1.7, "y": -0.2, "title": "Halsgefäß", "text": "Ein heller Streifen."},
        {"image": 3, "x": 0.5, "y": 0.5, "title": "Außerhalb", "text": "Gibt es nicht."},
        {"image": 1, "x": 0.4, "y": 0.4, "title": "Tumor", "text": "Rund."},
        {"image": 1, "x": 0.4, "y": 0.4, "title": "Bereich", "text": "Das Bild ist unauffällig."},
    ],
}


# --- headings -----------------------------------------------------------------------------------------
def test_title_is_created_updated_and_cleared(admin_client: TestClient, imported: dict) -> None:
    t2 = series_by_name(imported, "T2 tra")
    created = _comment(
        admin_client, imported["id"], scope="slice", seriesId=t2["id"], fromIndex=1, title="  Hals-\n gefäße ",
        text="Heller Streifen",
    )  # fmt: skip
    assert created.status_code == 201, created.text
    comment = created.json()
    assert comment["title"] == "Hals- gefäße" and comment["kind"] == "user" and comment["aiModel"] is None
    renamed = admin_client.patch(f"{API}/comments/{comment['id']}", json={"title": "Halsgefäße"})
    assert renamed.status_code == 200 and renamed.json()["title"] == "Halsgefäße"
    untouched = admin_client.patch(f"{API}/comments/{comment['id']}", json={"level": "flagged"})
    assert untouched.json()["title"] == "Halsgefäße"  # not sent -> kept
    assert admin_client.patch(f"{API}/comments/{comment['id']}", json={"title": "   "}).json()["title"] is None
    admin_client.patch(f"{API}/comments/{comment['id']}", json={"title": "Seitenventrikel"})
    assert admin_client.patch(f"{API}/comments/{comment['id']}", json={"title": None}).json()["title"] is None
    empty = _comment(admin_client, imported["id"], scope="study", title="", text="x").json()
    assert empty["title"] is None
    too_long = _comment(admin_client, imported["id"], scope="study", title="x" * 121)
    assert too_long.status_code == 422


def test_comment_list_finds_title_and_filters_kind(admin_client: TestClient, person: dict, imported: dict) -> None:
    _comment(admin_client, imported["id"], scope="study", title="Seitenventrikel", text="Eigene Notiz")
    add_local_provider(admin_client, supportsVision=True)
    answer, _fake = _ask(admin_client, person, imported, openai_reply("Auf [B1] ist eine axiale Schicht zu sehen."))
    _ai_comment(admin_client, imported, answer)
    url = f"{API}/studies/{imported['id']}/comments"
    assert [c["title"] for c in admin_client.get(url, params={"q": "ventrikel"}).json()["items"]] == ["Seitenventrikel"]
    assert [c["kind"] for c in admin_client.get(url, params={"kind": "ai"}).json()["items"]] == ["ai"]
    assert [c["kind"] for c in admin_client.get(url, params={"kind": "user"}).json()["items"]] == ["user"]


# --- saved AI answers ---------------------------------------------------------------------------------
def test_ask_returns_signature_ai_model_and_study(
    admin_client: TestClient, app: FastAPI, person: dict, imported: dict
) -> None:
    add_local_provider(admin_client, supportsVision=True)
    answer, fake = _ask(admin_client, person, imported, openai_reply("Auf [B1] ist eine axiale Schicht zu sehen."))
    assert answer["studyId"] == imported["id"] and answer["points"] == [] and answer["warning"] is None
    assert answer["aiModel"] == f"LM Studio Test · {answer['model']}" and answer["model"] == "local-model"
    with app.state.db.session() as session:
        user = session.scalars(select(User)).one()
    expected = ai.signature(app.state.secret, user.id, imported["id"], answer["aiModel"], answer["text"])
    assert answer["signature"] == expected
    assert "response_format" not in fake.bodies()[0]  # without points nothing changes in the request


def test_ai_comment_needs_a_valid_signature(
    admin_client: TestClient, member_client: TestClient, grant, person: dict, imported: dict
) -> None:
    add_local_provider(admin_client, supportsVision=True)
    answer, _fake = _ask(admin_client, person, imported, openai_reply("Auf [B1] ist eine axiale Schicht zu sehen."))
    base = {"scope": "study", "kind": "ai", "text": answer["text"], "aiModel": answer["aiModel"]}
    for body in (
        base,  # missing signature
        {**base, "aiSignature": "0" * 64},  # wrong signature
        {**base, "aiSignature": "ä" * 10},  # not even hex
        {**base, "aiSignature": answer["signature"], "text": answer["text"] + " Und ein Tumor."},  # tampered text
        {**base, "aiSignature": answer["signature"], "aiModel": "Anderes Modell"},  # tampered model
    ):
        response = _comment(admin_client, imported["id"], **body)
        assert response.status_code == 400, body
        assert response.json()["detail"]["code"] == "imaging_ai_signature"
    grant(person["id"], "write")  # the signature belongs to the user who asked
    stolen = _comment(member_client, imported["id"], **base, aiSignature=answer["signature"])
    assert stolen.status_code == 400 and stolen.json()["detail"]["code"] == "imaging_ai_signature"
    saved = _ai_comment(admin_client, imported, answer, title="KI-Beschreibung")
    assert saved["kind"] == "ai" and saved["aiModel"] == answer["aiModel"] and saved["text"] == answer["text"]
    # an own comment ignores signature and model
    own = _comment(admin_client, imported["id"], scope="study", text="Eigene Worte", aiModel="x", aiSignature="y")
    assert own.status_code == 201 and own.json()["kind"] == "user" and own.json()["aiModel"] is None


def test_ai_text_is_locked_but_heading_level_and_tags_change(
    admin_client: TestClient, person: dict, imported: dict
) -> None:
    add_local_provider(admin_client, supportsVision=True)
    answer, _fake = _ask(admin_client, person, imported, openai_reply("Auf [B1] ist eine axiale Schicht zu sehen."))
    saved = _ai_comment(admin_client, imported, answer)
    url = f"{API}/comments/{saved['id']}"
    locked = admin_client.patch(url, json={"text": "Eigener Text"})
    assert locked.status_code == 400 and locked.json()["detail"]["code"] == "imaging_ai_text_locked"
    t2 = series_by_name(imported, "T2 tra")
    changed = admin_client.patch(
        url,
        json={"text": answer["text"], "title": "Axiale Schicht", "level": "question", "tags": ["Termin"],
              "scope": "slice", "seriesId": t2["id"], "fromIndex": 2, "shape": {"kind": "point", "x": 0.3, "y": 0.6}},
    )  # fmt: skip
    assert changed.status_code == 200, changed.text
    body = changed.json()
    assert body["text"] == answer["text"] and body["kind"] == "ai" and body["title"] == "Axiale Schicht"
    assert body["level"] == "question" and body["tags"] == ["Termin"] and body["shape"]["x"] == 0.3
    assert body["scope"] == "slice" and body["fromIndex"] == 2
    assert admin_client.get(url).json()["text"] == answer["text"]


# --- image points -------------------------------------------------------------------------------------
def test_points_preview_asks_for_structured_output(
    admin_client: TestClient, app: FastAPI, person: dict, imported: dict
) -> None:
    add_local_provider(admin_client, supportsVision=True)
    preview = _preview(admin_client, person, imported, points=True)
    assert preview["schema"] == ai.POINTS_SCHEMA and "BILDPUNKTE" in preview["system"]
    assert len(preview["images"]) == 2
    t2, t1 = series_by_name(imported, "T2 tra"), series_by_name(imported, "T1 sag")
    with app.state.db.session() as session:
        row = session.get(AiEgress, preview["id"])
        assert row is not None and row.structured is True
        frames = row.context_json["frames"]
        assert row.context_json["points"] is True and row.context_json["study_id"] == imported["id"]
    assert [(f["series_id"], f["index"]) for f in frames] == [(t2["id"], 4), (t1["id"], 1)]
    assert all(isinstance(f["sop_uid"], str) and f["frame"] == 0 for f in frames)
    plain = _preview(admin_client, person, imported)
    assert plain["schema"] is None and "BILDPUNKTE" not in plain["system"]


def test_points_are_mapped_clamped_guarded_and_signed(
    admin_client: TestClient, app: FastAPI, person: dict, imported: dict
) -> None:
    add_local_provider(admin_client, supportsVision=True)
    answer, fake = _ask(admin_client, person, imported, openai_reply(json.dumps(POINTS_REPLY)), points=True)
    body = fake.bodies()[0]
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["schema"] == ai.POINTS_SCHEMA
    assert sum(1 for p in body["messages"][-1]["content"] if p["type"] == "image_url") == 2  # images + schema
    assert answer["text"] == POINTS_REPLY["answer"] and answer["replaced"] is False
    t2, t1 = series_by_name(imported, "T2 tra"), series_by_name(imported, "T1 sag")
    first, second = answer["points"]
    assert (first["seriesId"], first["index"], first["x"], first["y"]) == (t2["id"], 4, 0.25, 0.5)
    assert first["title"] == "Seitenventrikel" and first["text"] == "Ein dunkler, länglicher Bereich."
    assert (second["seriesId"], second["index"], second["x"], second["y"]) == (t1["id"], 1, 1.0, 0.0)
    assert first["sopUid"] and first["frame"] == 0
    assert answer["warning"] == (
        "3 Bildpunkt(e) weggelassen: Sie passten zu keinem Bild oder klangen nach einer Bewertung."
    )
    with app.state.db.session() as session:
        user = session.scalars(select(User)).one()
    expected = ai.signature(app.state.secret, user.id, imported["id"], answer["aiModel"], first["text"])
    assert first["signature"] == expected

    # a point is saved as an AI comment on its slice, with the point as shape
    saved = _comment(
        admin_client, imported["id"], scope="slice", seriesId=first["seriesId"], fromIndex=first["index"],
        sopUid=first["sopUid"], frame=first["frame"], shape={"kind": "point", "x": first["x"], "y": first["y"]},
        title=first["title"], kind="ai", text=first["text"], aiModel=answer["aiModel"], aiSignature=first["signature"],
    )  # fmt: skip
    assert saved.status_code == 201, saved.text
    assert saved.json()["title"] == "Seitenventrikel" and saved.json()["shape"] == {
        "kind": "point", "x": 0.25, "y": 0.5, "w": None, "h": None,
    }  # fmt: skip
    # the point's signature does not fit another point's text
    forged = _comment(admin_client, imported["id"], scope="study", kind="ai", text=second["text"],
                      aiModel=answer["aiModel"], aiSignature=first["signature"])  # fmt: skip
    assert forged.status_code == 400


def test_points_with_anthropic_use_native_structured_output(
    admin_client: TestClient, person: dict, imported: dict
) -> None:
    add_cloud_provider(admin_client, supportsVision=True)
    set_local_only(admin_client, False)
    reply = {"answer": "Auf [B2] ist eine sagittale Schicht zu sehen.", "points": [POINTS_REPLY["points"][1]]}
    answer, fake = _ask(admin_client, person, imported, anthropic_reply(json.dumps(reply)), points=True)
    body = fake.bodies()[0]
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["output_config"]["format"]["schema"]["additionalProperties"] is False
    assert sum(1 for b in body["messages"][-1]["content"] if b["type"] == "image") == 2
    assert answer["aiModel"] == "Claude Test · claude-sonnet-5-5"
    assert [(p["title"], p["x"], p["y"]) for p in answer["points"]] == [("Halsgefäß", 1.0, 0.0)]


def test_unreadable_points_fall_back_to_the_text(admin_client: TestClient, person: dict, imported: dict) -> None:
    add_local_provider(admin_client, supportsVision=True)
    wrong_shape = json.dumps({"answer": "Auf [B1] ist eine axiale Schicht zu sehen.", "points": "keine"})
    answer, _fake = _ask(admin_client, person, imported, openai_reply(wrong_shape), points=True)
    assert answer["text"] == "Auf [B1] ist eine axiale Schicht zu sehen." and answer["points"] == []
    assert answer["warning"] == "Die KI hat keine lesbaren Bildpunkte geliefert. Hier ist ihre Antwort als Text."

    prose = "Auf [B1] sieht man eine axiale Schicht mit hellen Rändern."
    answer, _fake = _ask(admin_client, person, imported, openai_reply(prose), points=True)  # no JSON at all
    assert answer["text"] == prose and answer["points"] == [] and answer["warning"]
    assert answer["signature"] and answer["aiModel"] == "LM Studio Test · local-model"

    answer, _fake = _ask(admin_client, person, imported, openai_reply("Das ist ein Tumor."), points=True)
    assert answer["replaced"] is True and answer["text"].startswith("Das kann ich nicht beurteilen")

    preview = _preview(admin_client, person, imported, points=True)  # empty answer: still a provider error
    with FakeLLM(openai_reply("")).installed():
        failed = admin_client.post(ASK, json={"previewId": preview["id"], "sha256": preview["sha256"]})
    assert failed.status_code == 502 and failed.json()["detail"]["code"] == "ai_provider_error"


def test_read_points_is_pure_and_strict() -> None:
    frames = [
        {"series_id": "s1", "index": 3, "sop_uid": "1.2.3", "frame": 0},
        {"series_id": "s2", "index": 0, "sop_uid": None, "frame": None},
    ]

    def point(**extra: Any) -> dict[str, Any]:
        return {"image": 1, "x": 0.5, "y": 0.5, "title": "Seitenventrikel", "text": "Dunkler Bereich.", **extra}

    data = {
        "answer": "Text",
        "points": [
            point(x=0.123456, y=0.987654),
            point(image=2, x=-3, y=2),
            point(image=0),
            point(image=3),
            point(image=1.5),
            point(image=True),
            point(x=math.nan),
            point(y=math.inf),
            point(x="0.5"),
            point(title="   "),
            point(title=7),
            point(title="Unauffällig"),
            point(text="Das spricht für eine Entzündung."),
            point(text="This suggests an infarct."),
            point(title="x" * 300),
            "kein Punkt",
        ],
    }
    reply = ai.read_points(data, "roh", frames, "de")
    assert reply.readable and reply.answer == "Text"
    assert [(p.series_id, p.index, p.x, p.y) for p in reply.points] == [
        ("s1", 3, 0.1235, 0.9877),
        ("s2", 0, 0.0, 1.0),
        ("s1", 3, 0.5, 0.5),
    ]
    assert reply.points[0].sop_uid == "1.2.3" and reply.points[1].sop_uid is None
    assert len(reply.points[2].title) == 120
    assert reply.dropped == 13
    many = ai.read_points({"answer": "", "points": [point() for _ in range(11)]}, "", frames, "de")
    assert len(many.points) == ai.MAX_POINTS and many.dropped == 3
    assert ai.read_points({"answer": "A", "points": None}, "roh", frames, "de").readable is False
    no_answer = ai.read_points({"antwort": "A", "points": []}, "roh", frames, "de")
    assert not no_answer.readable and no_answer.answer == "roh" and no_answer.points == []
    assert ai.read_points(["x"], "roh", frames, "de").answer == "roh"
    assert ai.read_points({"answer": "A", "points": [point(image=1)]}, "", [], "de").points == []


# --- AI comments elsewhere ----------------------------------------------------------------------------
def test_ai_comments_are_labelled_in_thea_search_export_and_backup(
    admin_client: TestClient, app: FastAPI, person: dict, imported: dict
) -> None:
    add_local_provider(admin_client, supportsVision=True)
    answer, _fake = _ask(admin_client, person, imported, openai_reply("Auf [B1] ist eine axiale Schicht zu sehen."))
    t2 = series_by_name(imported, "T2 tra")
    saved = _ai_comment(admin_client, imported, answer, scope="slice", seriesId=t2["id"], fromIndex=4,
                        title="Gefäßbereich")  # fmt: skip
    own = _comment(admin_client, imported["id"], scope="study", title="Halsgefäße", text="Selbst gesehen").json()

    hits = admin_client.get("/api/v1/search", params={"q": "Gefäßbereich"}).json()["items"]
    hit = next(h for h in hits if h["type"] == "imaging_comment")
    assert hit["id"] == saved["id"] and hit["title"] == "Gefäßbereich"
    assert hit["snippet"].startswith("KI-Kommentar · T2 tra · Schicht 5")
    own_hits = admin_client.get("/api/v1/search", params={"q": "Halsgef"}).json()["items"]
    own_hit = next(h for h in own_hits if h["type"] == "imaging_comment")
    assert own_hit["id"] == own["id"] and own_hit["snippet"].startswith("Kommentar · ganze Untersuchung")

    context = {
        "module": "imaging",
        "screen": "viewer",
        "personId": person["id"],
        "entities": [{"type": "imaging_study", "id": imported["id"]}],
    }
    with app.state.db.session() as session:
        user = session.scalars(select(User)).one()
        resolved = resolve_context(session, user, TheaContext.model_validate(context), app.state.registry)
        facts = {f.label: f for f in ImagingThea().facts(resolved, session)}
    ai_label = (
        "KI-Kommentar (Serie „T2 tra“ · Schicht 5, Stufe „Notiz“) – gespeicherte KI-Beschreibung, "
        "nicht die eigene Beobachtung"
    )
    assert facts[ai_label].value == f"Gefäßbereich: {answer['text']}"
    assert facts[ai_label].source.ref.label == "KI-Kommentar · T2 tra · Schicht 5"
    assert facts["Eigener Kommentar (ganze Untersuchung, Stufe „Notiz“)"].value == "Halsgefäße: Selbst gesehen"
    assert not any(label.startswith("Eigener Kommentar (Serie „T2 tra“") for label in facts)

    export = admin_client.get("/api/v1/export", params={"person_id": person["id"]}).json()["modules"]["imaging"]
    rows = {c["id"]: c for c in export["imaging_comment"]}
    assert rows[saved["id"]]["kind"] == "ai" and rows[saved["id"]]["ai_model"] == answer["aiModel"]
    assert rows[own["id"]]["kind"] == "user" and rows[own["id"]]["title"] == "Halsgefäße"

    bundle = admin_client.post(f"{API}/studies/{imported['id']}/review/export").json()
    entry = next(c for c in bundle["comments"] if c["id"] == saved["id"])
    assert (entry["kind"], entry["aiModel"], entry["title"]) == ("ai", answer["aiModel"], "Gefäßbereich")

    # outgoing notes for a new AI question mark the saved answer as AI, never as the person's statement
    preview = _preview(admin_client, person, imported)
    message = preview["messages"][0]["text"]
    assert (
        "(Serie „T2 tra“ · Schicht 5 · Notiz · gespeicherte KI-Antwort, keine Aussage der Person) Gefäßbereich: "
        in message
    )
    assert "(ganze Untersuchung · Notiz) Halsgefäße: Selbst gesehen" in message


def test_backup_round_trip_keeps_ai_label_and_rejects_forged_ai_text(
    admin_client: TestClient, person: dict, imported: dict
) -> None:
    add_local_provider(admin_client, supportsVision=True)
    answer, _fake = _ask(admin_client, person, imported, openai_reply("Auf [B1] ist eine axiale Schicht zu sehen."))
    saved = _ai_comment(admin_client, imported, answer, title="Axial")
    sid = imported["id"]
    bundle = admin_client.post(f"{API}/studies/{sid}/review/export").json()
    entry = next(c for c in bundle["comments"] if c["id"] == saved["id"])
    newer = {**entry, "title": "Axiale Schicht", "updatedAt": "2099-01-01T00:00:00Z"}
    forged = {**entry, "id": "forged-1", "text": "Das ist ein Tumor.", "updatedAt": "2099-01-01T00:00:00Z"}
    own = {**entry, "id": "own-1", "kind": "user", "aiModel": "x", "text": "Ich frage nach einem Tumor."}
    result = admin_client.post(
        f"{API}/studies/{sid}/review/import", json={**bundle, "comments": [newer, forged, own]}
    ).json()
    assert result["comments"] == {"added": 1, "updated": 1, "unchanged": 0} and result["skipped"] == 1
    comments = {c["text"]: c for c in admin_client.get(f"{API}/studies/{sid}/comments").json()["items"]}
    assert comments[answer["text"]]["kind"] == "ai" and comments[answer["text"]]["title"] == "Axiale Schicht"
    assert comments["Ich frage nach einem Tumor."]["kind"] == "user"
    assert comments["Ich frage nach einem Tumor."]["aiModel"] is None
    assert "Das ist ein Tumor." not in comments


def test_downgrade_keeps_heading_and_ai_marker_in_the_text(
    admin_client: TestClient, app: FastAPI, person: dict, imported: dict
) -> None:
    add_local_provider(admin_client, supportsVision=True)
    answer, _fake = _ask(admin_client, person, imported, openai_reply("Auf [B1] ist eine axiale Schicht zu sehen."))
    saved = _ai_comment(admin_client, imported, answer, title="Axial")
    own = _comment(admin_client, imported["id"], scope="study", title="Halsgefäße", text="Selbst gesehen").json()
    only_title = _comment(admin_client, imported["id"], scope="study", title="Seitenventrikel").json()
    db = app.state.db
    config = alembic_config(db)
    command.downgrade(config, BEFORE)
    command.upgrade(config, "head")
    with db.session() as session:
        rows = {c.id: c for c in session.scalars(select(ImagingComment))}
    assert rows[saved["id"]].text == f"[KI] Axial\n{answer['text']}"
    assert rows[own["id"]].text == "Halsgefäße\nSelbst gesehen"
    assert rows[only_title["id"]].text == "Seitenventrikel"
    assert all(r.kind == "user" and r.title is None and r.ai_model is None for r in rows.values())
