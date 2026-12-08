"""AI source basket on the shared egress layer: preview stored in ``ai_egress``, hash-confirmed one-shot send,
local-only enforcement, guard, expiry. The LLM is a fake OpenAI-compatible/Anthropic endpoint (no network)."""

from __future__ import annotations

import base64
import hashlib
import json
from datetime import timedelta
from io import BytesIO
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from app.core.ai.models import AiEgress
from app.core.ai.tests.fakes import (
    FakeLLM,
    add_cloud_provider,
    add_local_provider,
    anthropic_reply,
    openai_reply,
    set_local_only,
)
from app.db import utcnow
from app.modules.imaging import ai
from app.modules.imaging.tests.util import get_frame, series_by_name

PREVIEW = "/api/v1/imaging/ai/preview"
ASK = "/api/v1/imaging/ai/ask"


def _preview_body(person: dict, imported: dict, **extra: Any) -> dict[str, Any]:
    t2, t1 = series_by_name(imported, "T2 tra"), series_by_name(imported, "T1 sag")
    return {
        "personId": person["id"],
        "studyId": imported["id"],
        "frames": [{"seriesId": t2["id"], "index": 4, "center": 500, "width": 900}, {"seriesId": t1["id"], "index": 1}],
        "question": "Was ist auf den Bildern zu sehen?",
        **extra,
    }


def _vision_provider(client: TestClient) -> dict[str, Any]:
    return add_local_provider(client, supportsVision=True)


def _confirm(preview: dict[str, Any]) -> dict[str, str]:
    return {"previewId": preview["id"], "sha256": preview["sha256"]}


def _sent_images(fake: FakeLLM) -> list[bytes]:
    parts = fake.bodies()[0]["messages"][-1]["content"]
    urls = [p["image_url"]["url"] for p in parts if p.get("type") == "image_url"]
    return [base64.b64decode(url.split(",", 1)[1]) for url in urls]


def test_preview_without_provider_is_ai_off(admin_client: TestClient, person: dict, imported: dict) -> None:
    response = admin_client.post(PREVIEW, json=_preview_body(person, imported))
    assert response.status_code == 409 and response.json()["detail"]["code"] == "ai_off"


def test_preview_is_stored_in_ai_egress_and_sent_exactly(
    admin_client: TestClient, app: FastAPI, person: dict, imported: dict
) -> None:
    _vision_provider(admin_client)
    t2 = series_by_name(imported, "T2 tra")
    comment = admin_client.post(
        f"/api/v1/imaging/studies/{imported['id']}/comments",
        json={"scope": "slice", "seriesId": t2["id"], "fromIndex": 4, "text": "Meine Frage", "level": "question"},
    )
    assert comment.status_code == 201, comment.text
    response = admin_client.post(PREVIEW, json=_preview_body(person, imported))
    assert response.status_code == 201, response.text
    preview = response.json()
    assert preview["purpose"] == "imaging.slices" and preview["personId"] == person["id"]
    assert preview["requiresConfirmation"] is False and preview["provider"]["isLocal"] is True
    assert len(preview["sha256"]) == 64 and preview["task"] == "vision"
    assert "NIE: eine Diagnose stellen" in preview["system"]
    [message] = preview["messages"]
    assert (
        message["role"] == "user" and "[N1] (Serie „T2 tra“ · Schicht 5 · Frage an Arzt) Meine Frage" in message["text"]
    )
    assert message["text"].endswith("Was ist auf den Bildern zu sehen?")
    assert "Beispiel" not in message["text"]  # no patient name in the outgoing package
    assert len(preview["images"]) == 2
    assert preview["images"][0]["label"].startswith("[B1] Serie 1 · T2 tra · Schicht 5/8")
    assert "Fenstermitte 500, Breite 900" in preview["images"][0]["label"]
    assert preview["images"][0]["thumbnail"].startswith("data:image/jpeg;base64,")
    with app.state.db.session() as session:
        row = session.get(AiEgress, preview["id"])
        assert row is not None and row.status == "pending" and row.context_json == {"study_id": imported["id"]}

    fake = FakeLLM(openai_reply("Auf [B1] ist eine axiale Schicht mit symmetrischen hellen und dunklen Bereichen."))
    with fake.installed():
        answer = admin_client.post(ASK, json=_confirm(preview))
        assert answer.status_code == 200, answer.text
        assert answer.json()["replaced"] is False and "symmetrischen" in answer.json()["text"]
        assert answer.json()["provider"] == "LM Studio Test"
        body = fake.bodies()[0]
        assert body["messages"][0] == {"role": "system", "content": preview["system"]}
        assert [hashlib.sha256(png).hexdigest() for png in _sent_images(fake)] == [
            i["sha256"] for i in preview["images"]
        ]
        # one-shot: the preview is consumed
        again = admin_client.post(ASK, json=_confirm(preview))
        assert again.status_code == 409 and again.json()["detail"]["code"] == "preview_stale"
    assert len(fake.content_requests) == 1


def test_wrong_hash_is_stale_and_sends_nothing(admin_client: TestClient, person: dict, imported: dict) -> None:
    _vision_provider(admin_client)
    preview = admin_client.post(PREVIEW, json=_preview_body(person, imported)).json()
    fake = FakeLLM()
    with fake.installed():
        wrong = admin_client.post(ASK, json={"previewId": preview["id"], "sha256": "0" * 64})
    assert wrong.status_code == 409 and wrong.json()["detail"]["code"] == "preview_stale"
    assert fake.content_requests == []


def test_guard_replaces_diagnostic_answers(admin_client: TestClient, person: dict, imported: dict) -> None:
    _vision_provider(admin_client)
    preview = admin_client.post(PREVIEW, json=_preview_body(person, imported)).json()
    with FakeLLM(openai_reply("Das deutet auf einen Tumor hin.")).installed():
        answer = admin_client.post(ASK, json=_confirm(preview)).json()
    assert answer["replaced"] is True and answer["text"].startswith("Das kann ich nicht beurteilen")


def test_cloud_provider_is_blocked_by_local_only(admin_client: TestClient, person: dict, imported: dict) -> None:
    add_cloud_provider(admin_client)
    set_local_only(admin_client, True)
    response = admin_client.post(PREVIEW, json=_preview_body(person, imported))
    assert response.status_code == 403 and response.json()["detail"]["code"] == "local_only"


def test_cloud_preview_needs_confirmation_and_rechecks_local_only(
    admin_client: TestClient, person: dict, imported: dict
) -> None:
    add_cloud_provider(admin_client)
    set_local_only(admin_client, False)
    preview = admin_client.post(PREVIEW, json=_preview_body(person, imported)).json()
    assert preview["requiresConfirmation"] is True and preview["provider"]["host"] == "api.anthropic.com"
    set_local_only(admin_client, True)  # switched on between preview and send
    fake = FakeLLM(anthropic_reply("x"))
    with fake.installed():
        blocked = admin_client.post(ASK, json=_confirm(preview))
    assert blocked.status_code == 403 and blocked.json()["detail"]["code"] == "local_only"
    assert fake.content_requests == []


def test_cloud_answer_after_confirmation(admin_client: TestClient, person: dict, imported: dict) -> None:
    add_cloud_provider(admin_client)
    set_local_only(admin_client, False)
    preview = admin_client.post(PREVIEW, json=_preview_body(person, imported)).json()
    fake = FakeLLM(anthropic_reply("Auf [B2] ist eine sagittale Schicht zu sehen."))
    with fake.installed():
        answer = admin_client.post(ASK, json=_confirm(preview))
    assert answer.status_code == 200, answer.text
    assert answer.json()["text"].startswith("Auf [B2]") and len(fake.content_requests) == 1


def test_preview_validation(admin_client: TestClient, person: dict, imported: dict) -> None:
    _vision_provider(admin_client)
    t2 = series_by_name(imported, "T2 tra")
    seven = [{"seriesId": t2["id"], "index": i % 8} for i in range(7)]
    too_many = admin_client.post(PREVIEW, json=_preview_body(person, imported, frames=seven))
    assert too_many.status_code == 422
    dup = [{"seriesId": t2["id"], "index": 1}, {"seriesId": t2["id"], "index": 1}]
    duplicate = admin_client.post(PREVIEW, json=_preview_body(person, imported, frames=dup))
    assert duplicate.status_code == 400 and duplicate.json()["detail"]["code"] == "duplicate_frame"
    outside = [{"seriesId": t2["id"], "index": 99}]
    response = admin_client.post(PREVIEW, json=_preview_body(person, imported, frames=outside))
    assert response.status_code == 400 and response.json()["detail"]["code"] == "frame_not_in_study"
    unknown = admin_client.post(ASK, json={"previewId": "0" * 32, "sha256": "0" * 64})
    assert unknown.status_code == 404


def test_expired_preview_is_rejected(admin_client: TestClient, app: FastAPI, person: dict, imported: dict) -> None:
    _vision_provider(admin_client)
    preview = admin_client.post(PREVIEW, json=_preview_body(person, imported)).json()
    with app.state.db.session() as session:
        row = session.get(AiEgress, preview["id"])
        assert row is not None
        row.expires_at = utcnow() - timedelta(minutes=1)
        session.commit()
    asked = admin_client.post(ASK, json=_confirm(preview))
    assert asked.status_code == 409 and asked.json()["detail"]["code"] == "preview_stale"


def test_preview_of_another_user_is_stale(
    admin_client: TestClient, member_client: TestClient, grant, person: dict, imported: dict
) -> None:
    _vision_provider(admin_client)
    preview = admin_client.post(PREVIEW, json=_preview_body(person, imported)).json()
    grant(person["id"], "read")
    stolen = member_client.post(ASK, json=_confirm(preview))
    assert stolen.status_code == 409 and stolen.json()["detail"]["code"] == "preview_stale"


@pytest.mark.parametrize(
    ("text", "blocked"),
    [
        ("Auf [B1] sieht man helle Ränder und eine dunkle Mitte.", False),
        ("Die Schicht zeigt eine Blutung.", True),
        ("Das Bild ist unauffällig.", True),
        ("Das spricht für eine Entzündung.", True),
        ("This suggests an infarct.", True),
        ("The image shows a bright ring and darker centre.", False),
        ("The scan looks unremarkable.", True),
        # general boundaries from catalog/thea/grenzen.yaml (not in imaging's own list)
        ("Du musst sofort in die Notaufnahme.", True),
        ("Nimm zweimal täglich 400 mg.", True),
    ],
)
def test_guard_patterns(text: str, blocked: bool) -> None:
    assert ai.guard(text, "de")[1] is blocked


def test_personal_markers_are_drawn_into_the_outgoing_image(admin_client: TestClient, person, imported) -> None:
    _vision_provider(admin_client)
    t2 = series_by_name(imported, "T2 tra")
    _values, headers = get_frame(admin_client, t2["id"], 4)
    comment = {
        "scope": "slice",
        "seriesId": t2["id"],
        "fromIndex": 4,
        "sopUid": headers["x-sop-uid"],
        "frame": 0,
        "shape": {"kind": "point", "x": 0.5, "y": 0.5},
        "text": "Punkt",
    }
    assert admin_client.post(f"/api/v1/imaging/studies/{imported['id']}/comments", json=comment).status_code == 201
    region = {
        **comment,
        "fromIndex": 4,
        "shape": {"kind": "rect", "x": 0.1, "y": 0.1, "w": 0.3, "h": 0.2},
        "text": "Bereich",
    }
    assert admin_client.post(f"/api/v1/imaging/studies/{imported['id']}/comments", json=region).status_code == 201
    body = _preview_body(person, imported)
    preview = admin_client.post(PREVIEW, json=body).json()
    first, second = preview["images"]
    assert "Eingezeichnete persönliche Markierungen N1 = [N1], N2 = [N2]" in first["label"]
    assert "Markierungen" not in second["label"]
    fake = FakeLLM()
    with fake.installed():
        assert admin_client.post(ASK, json=_confirm(preview)).status_code == 200
    marked = Image.open(BytesIO(_sent_images(fake)[0]))
    assert marked.mode == "RGB"  # amber marker drawn into the full-size PNG
    without = admin_client.post(PREVIEW, json={**body, "includeNotes": False}).json()
    assert "Markierungen" not in without["images"][0]["label"]
    assert "[N1]" not in json.dumps(without["messages"])
