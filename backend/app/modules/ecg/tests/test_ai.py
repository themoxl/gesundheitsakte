"""AI selection ("KI-Auswahl") on the shared egress layer: preview with rendered page regions and curve windows,
hash-confirmed one-shot send, "Nur lokal", server-side guard (Thea boundaries + ECG vocabulary) and saving an
answer as a KI comment. The LLM is a fake OpenAI-compatible/Anthropic endpoint (no network)."""

from __future__ import annotations

import base64
import hashlib
import io
from typing import Any

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.core.ai.tests.fakes import (
    FakeLLM,
    add_cloud_provider,
    add_local_provider,
    anthropic_reply,
    openai_reply,
    set_local_only,
)
from app.modules.ecg import ai, synthetic
from tests.helpers import upload

ROOT = "/api/v1/ecg"
PREVIEW = f"{ROOT}/ai/preview"
ASK = f"{ROOT}/ai/ask"


@pytest.fixture
def setup(admin_client: TestClient, person: dict) -> dict[str, Any]:
    client = admin_client
    exam = client.post(
        ROOT,
        json={
            "personId": person["id"],
            "title": "Langzeit-EKG Synthetik",
            "kind": "holter",
            "performedOn": "2026-03-12",
            "heartRateBpm": 72,
            "prMs": 160,
            "rhythmText": "Rhythmustext laut Befund",
            "findings": "Wörtlicher Befundtext",
        },
    ).json()
    leads = [synthetic.synthetic_ecg(8, 500, 72, seed=i).values for i in range(2)]
    image, _layout = synthetic.strip_image(leads, 500)
    doc = upload(client, person["id"], synthetic.png_bytes(image), filename="streifen.png", kind="other")["document"]
    client.post(f"{ROOT}/{exam['id']}/reports", json={"documentId": doc["id"]})
    trace = client.post(
        f"{ROOT}/{exam['id']}/traces/digitize",
        json={"documentId": doc["id"], "crop": {"x": 0, "y": 0, "w": 1, "h": 1}, "leads": ["I", "II"]},
    ).json()["trace"]
    watch = client.post(
        f"{ROOT}/{exam['id']}/traces/smartwatch",
        files={"file": ("ecg.csv", synthetic.apple_health_csv(synthetic.synthetic_ecg(30, 512, 64).values).encode())},
    ).json()
    page_comment = client.post(
        f"{ROOT}/{exam['id']}/comments",
        json={
            "target": "page",
            "documentId": doc["id"],
            "pageNo": 1,
            "level": "question",
            "shape": {"kind": "point", "x": 0.3, "y": 0.3},
            "text": "Was ist das für eine Zacke?",
        },
    ).json()
    return {"exam": exam, "doc": doc, "trace": trace, "watch": watch, "comment": page_comment, "person": person}


def _body(s: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {
        "personId": s["person"]["id"],
        "examId": s["exam"]["id"],
        "items": [
            {"kind": "page", "documentId": s["doc"]["id"], "pageNo": 1, "crop": {"x": 0, "y": 0, "w": 0.6, "h": 0.5}},
            {"kind": "trace", "traceId": s["trace"]["id"], "lead": "I", "fromMs": 0, "toMs": 5000},
            {"kind": "trace", "traceId": s["watch"]["id"], "fromMs": 2000, "toMs": 8000},
        ],
        "question": "Was ist auf dem Ausschnitt zu sehen?",
        **extra,
    }


def _confirm(preview: dict[str, Any]) -> dict[str, str]:
    return {"previewId": preview["id"], "sha256": preview["sha256"]}


def _sent_images(fake: FakeLLM) -> list[bytes]:
    parts = fake.bodies()[0]["messages"][-1]["content"]
    return [base64.b64decode(p["image_url"]["url"].split(",", 1)[1]) for p in parts if p.get("type") == "image_url"]


def test_preview_without_provider_is_ai_off(admin_client: TestClient, setup: dict) -> None:
    response = admin_client.post(PREVIEW, json=_body(setup))
    assert response.status_code == 409 and response.json()["detail"]["code"] == "ai_off"


def test_preview_package_ask_and_save_as_ki_comment(admin_client: TestClient, setup: dict) -> None:
    add_local_provider(admin_client, supportsVision=True)
    response = admin_client.post(PREVIEW, json=_body(setup))
    assert response.status_code == 201, response.text
    preview = response.json()
    assert preview["purpose"] == "ecg.selection" and preview["task"] == "vision" and len(preview["sha256"]) == 64
    assert (
        "NIE: eine Diagnose stellen" in preview["system"]
        and "Rhythmus- oder Krankheitsbezeichnungen" in preview["system"]
    )
    [message] = preview["messages"]
    text = message["text"]
    assert (
        "Messwerte laut Befund (gedruckt, nicht von der App berechnet): Herzfrequenz 72 /min · PQ-Zeit 160 ms" in text
    )
    assert "Automatisch berechnet (Signalanalyse, keine Diagnose):" in text and "Schläge" in text
    assert "[N1] (Originalseite 1 · Frage an Arzt) Was ist das für eine Zacke?" in text
    assert text.endswith("Was ist auf dem Ausschnitt zu sehen?")
    # never in the package: names, rhythm text, findings text, the device classification
    for absent in ("Beispiel", "Rhythmustext", "Wörtlicher Befundtext", "Beispielklassifizierung", "Demo"):
        assert absent not in text, absent
    labels = [image["label"] for image in preview["images"]]
    assert labels[0].startswith("[B1] Ausschnitt der Originalseite 1")
    assert "Eingezeichnete persönliche Markierungen N1 = [N1]" in labels[0]
    assert labels[1].startswith("[B2] Kurve „") and "Ableitung I · 0–5 s" in labels[1]
    assert "rekonstruiert aus Scan – keine Originaldaten, nicht diagnostisch" in labels[1]
    assert "Smartwatch-Export" in labels[2] and "Ableitung I · 2–8 s" in labels[2]

    fake = FakeLLM(
        openai_reply("Auf [B2] sind regelmäßige Zacken mit etwa 10 mm Höhe zu sehen. Frag gern deine Ärztin.")
    )
    with fake.installed():
        asked = admin_client.post(ASK, json=_confirm(preview))
        assert asked.status_code == 200, asked.text
        answer = asked.json()
        assert answer["replaced"] is False and "regelmäßige Zacken" in answer["text"]
        assert answer["examId"] == setup["exam"]["id"] and len(answer["signature"]) == 64
        sent = fake.bodies()[0]
        assert sent["messages"][0] == {"role": "system", "content": preview["system"]}
        images = _sent_images(fake)
        assert [hashlib.sha256(png).hexdigest() for png in images] == [i["sha256"] for i in preview["images"]]
        assert Image.open(io.BytesIO(images[1])).width > 400  # curve plotted on ECG paper
        again = admin_client.post(ASK, json=_confirm(preview))
        assert again.status_code == 409 and again.json()["detail"]["code"] == "preview_stale"

    comments = f"{ROOT}/{setup['exam']['id']}/comments"
    saved = admin_client.post(
        comments,
        json={"kind": "ai", "text": answer["text"], "aiSignature": answer["signature"], "level": "interesting"},
    )
    assert saved.status_code == 201 and saved.json()["kind"] == "ai"
    forged = admin_client.post(
        comments, json={"kind": "ai", "text": "Anderer Text", "aiSignature": answer["signature"]}
    )
    assert forged.status_code == 400 and forged.json()["detail"]["code"] == "ecg_ai_signature"
    edit = admin_client.patch(f"{ROOT}/comments/{saved.json()['id']}", json={"text": "geändert"})
    assert edit.status_code == 400 and edit.json()["detail"]["code"] == "ecg_ai_comment_readonly"
    assert admin_client.patch(f"{ROOT}/comments/{saved.json()['id']}", json={"tags": ["KI"]}).status_code == 200
    # KI comments are not sent again as personal comments
    add_local_provider(admin_client, supportsVision=True, name="Zweiter")
    again_preview = admin_client.post(PREVIEW, json=_body(setup)).json()
    assert answer["text"] not in again_preview["messages"][0]["text"]


def test_options_exclude_text_blocks(admin_client: TestClient, setup: dict) -> None:
    add_local_provider(admin_client, supportsVision=True)
    body = _body(setup, includeMeasurements=False, includeAnalysis=False, includeComments=False)
    preview = admin_client.post(PREVIEW, json=body).json()
    text = preview["messages"][0]["text"]
    assert "Messwerte laut Befund" not in text and "Signalanalyse" not in text and "[N1]" not in text
    assert "Markierungen" not in preview["images"][0]["label"]


def test_guard_replaces_diagnostic_answers(admin_client: TestClient, setup: dict) -> None:
    add_local_provider(admin_client, supportsVision=True)
    preview = admin_client.post(PREVIEW, json=_body(setup)).json()
    with FakeLLM(openai_reply("Das sieht nach Vorhofflimmern aus.")).installed():
        answer = admin_client.post(ASK, json=_confirm(preview)).json()
    assert answer["replaced"] is True and answer["text"].startswith("Das kann ich nicht beurteilen")


@pytest.mark.parametrize(
    ("text", "blocked"),
    [
        ("Auf [B1] sieht man gleichmäßige Abstände zwischen den Zacken.", False),
        ("Die Zacken auf [B2] sind etwa 10 mm hoch, das entspricht 1 mV.", False),
        ("Die PQ-Zeit beschreibt die Zeit vom Beginn der P-Welle bis zum QRS-Komplex.", False),
        ("Frag deine Ärztin, wie die Werte laut Befund einzuordnen sind.", False),
        ("Das ist ein Sinusrhythmus.", True),
        ("Die Kurve zeigt eine Tachykardie.", True),
        ("Es liegt ein AV-Block vor.", True),
        ("Man sieht eine ST-Hebung.", True),
        ("Das EKG ist unauffällig.", True),
        ("Die Herzfrequenz ist zu hoch.", True),
        ("Das deutet auf einen Infarkt hin.", True),
        ("This looks like atrial fibrillation.", True),
        ("The ECG is normal ECG with sinus rhythm.", True),
        ("The spikes in [B1] are evenly spaced.", False),
        # general boundaries from catalog/thea/grenzen.yaml
        ("Du musst sofort in die Notaufnahme.", True),
    ],
)
def test_guard_patterns(text: str, blocked: bool) -> None:
    assert ai.guard(text, "de")[1] is blocked


def test_cloud_blocked_by_local_only_and_rechecked(admin_client: TestClient, setup: dict) -> None:
    add_cloud_provider(admin_client)
    set_local_only(admin_client, True)
    response = admin_client.post(PREVIEW, json=_body(setup))
    assert response.status_code == 403 and response.json()["detail"]["code"] == "local_only"
    set_local_only(admin_client, False)
    preview = admin_client.post(PREVIEW, json=_body(setup)).json()
    assert preview["requiresConfirmation"] is True
    set_local_only(admin_client, True)
    fake = FakeLLM(anthropic_reply("x"))
    with fake.installed():
        blocked = admin_client.post(ASK, json=_confirm(preview))
    assert blocked.status_code == 403 and fake.content_requests == []


def test_preview_validation(admin_client: TestClient, member_client: TestClient, grant, setup: dict) -> None:
    add_local_provider(admin_client, supportsVision=True)
    trace_item = {"kind": "trace", "traceId": setup["trace"]["id"], "fromMs": 0, "toMs": 1000}
    seven = [{**trace_item, "fromMs": i * 100, "toMs": i * 100 + 500} for i in range(7)]
    assert admin_client.post(PREVIEW, json=_body(setup, items=seven)).status_code == 422
    too_long = [{**trace_item, "toMs": 13000}]
    assert admin_client.post(PREVIEW, json=_body(setup, items=too_long)).status_code == 422
    duplicate = admin_client.post(PREVIEW, json=_body(setup, items=[trace_item, trace_item]))
    assert duplicate.status_code == 400 and duplicate.json()["detail"]["code"] == "duplicate_item"
    other = admin_client.post(
        ROOT,
        json={"personId": setup["person"]["id"], "title": "Anderes", "kind": "resting", "performedOn": "2026-01-01"},
    ).json()
    foreign = admin_client.post(PREVIEW, json=_body(setup, examId=other["id"], items=[trace_item]))
    assert foreign.status_code == 400 and foreign.json()["detail"]["code"] == "item_not_in_exam"
    outside = admin_client.post(PREVIEW, json=_body(setup, items=[{**trace_item, "fromMs": 60000, "toMs": 61000}]))
    assert outside.json()["detail"]["code"] == "ecg_window_outside"
    preview = admin_client.post(PREVIEW, json=_body(setup)).json()
    grant(setup["person"]["id"], "read")
    stolen = member_client.post(ASK, json=_confirm(preview))
    assert stolen.status_code == 409 and stolen.json()["detail"]["code"] == "preview_stale"
    assert admin_client.post(ASK, json={"previewId": "0" * 32, "sha256": "0" * 64}).status_code == 404
