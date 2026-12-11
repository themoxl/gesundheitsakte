"""Capture pipeline end to end with a fake LLM: strategy, extraction job, generic checks, review, apply, learn."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any, ClassVar

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.ai.tests.fakes import FakeLLM, add_cloud_provider, add_local_provider, openai_reply, set_local_only
from app.core.capture.checks import date_variants, number_variants
from app.core.capture.contract import CaptureContext
from app.modules._template.capture import TemplateCaptureSchema, TemplatePayload
from app.modules._template.plugin import plugin as template_plugin
from app.plugins import Plugin
from tests.helpers import ORIGIN, PASSWORD, create_person, make_pdf, make_scanned_pdf, upload

LEARNED: list[tuple[Any, Any]] = []


class LearningSchema(TemplateCaptureSchema):
    kind: ClassVar[str] = "learning.entries"
    module: ClassVar[str] = "learning"

    def learn(
        self, original: TemplatePayload, corrected: TemplatePayload, ctx: CaptureContext, session: Session
    ) -> None:
        LEARNED.append((original.items[0].title, corrected.items[0].title))


PDF_LINES = ["Synthetische Praxis Beispiel", "Eintrag: Kontrolltermin am 12.03.2026", "Wert 1,5 mg/dl"]
GOOD = {"items": [{"title": "Kontrolltermin", "entry_date": "2026-03-12", "value": 1.5}]}


@pytest.fixture
def cclient(make_app) -> Iterator[TestClient]:
    LEARNED.clear()
    learning = Plugin(name="learning", capture_schemas=[LearningSchema()])
    app = make_app(extra_plugins=[template_plugin, learning])
    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        assert client.post("/api/v1/auth/setup", json={"username": "admin", "password": PASSWORD}).status_code == 201
        yield client


def run_jobs(client: TestClient) -> int:
    return client.app.state.job_runner.run_until_idle()  # type: ignore[attr-defined]


def document(client: TestClient, person_id: str, data: bytes | None = None) -> dict:
    doc = upload(client, person_id, data or make_pdf([PDF_LINES]), kind="other")["document"]
    run_jobs(client)
    return doc


def test_value_variants() -> None:
    assert {"1.5", "1,5"} <= set(number_variants(1.5))
    assert {"145", "145,0"} <= set(number_variants(145.0))
    assert "1.234" in number_variants(1234)
    assert {"12.03.2026", "12.3.2026", "2026-03-12"} <= set(date_variants("2026-03-12"))


def test_extract_without_ai_is_a_clear_error(cclient: TestClient) -> None:
    person = create_person(cclient)
    doc = document(cclient, person["id"])
    response = cclient.post("/api/v1/capture/extract", json={"documentId": doc["id"], "kind": "template.entries"})
    assert response.status_code == 409 and response.json()["detail"]["code"] == "ai_off"


def test_local_text_extraction_end_to_end(cclient: TestClient) -> None:
    person = create_person(cclient)
    doc = document(cclient, person["id"])
    add_local_provider(cclient)
    invented = {"items": [*GOOD["items"], {"title": "Erfundener Termin", "entry_date": "2026-03-12", "value": 9.9}]}
    fake = FakeLLM(openai_reply(json.dumps(invented)))
    with fake.installed():
        started = cclient.post("/api/v1/capture/extract", json={"documentId": doc["id"], "kind": "template.entries"})
        assert started.status_code == 202, started.text
        capture = started.json()
        assert capture["status"] == "extracting" and capture["strategy"] == "text" and capture["jobId"]
        run_jobs(cclient)
    body = fake.bodies()[0]
    assert body["response_format"]["type"] == "json_schema"
    assert "Kontrolltermin" in body["messages"][-1]["content"] and "=== Seite 1 ===" in body["messages"][-1]["content"]
    assert "Nichts erfinden" in body["messages"][0]["content"]
    result = cclient.get(f"/api/v1/capture/{capture['id']}").json()
    assert result["status"] == "review" and result["method"] == "llm" and result["model"] == "local-model"
    assert result["hasExtraction"] is True and result["confirmed"] == []
    checks = {(c["item"], c["rule"]): c for c in result["checks"]}
    found = checks[("/items/0/title", "value_in_text")]
    assert found["status"] == "ok" and found["pageNo"] == 1 and found["bbox"] and len(found["bbox"]) == 4
    assert checks[("/items/0/value", "value_in_text")]["status"] == "ok"  # 1.5 vs "1,5"
    assert checks[("/items/0/entry_date", "value_in_text")]["status"] == "ok"  # ISO vs 12.03.2026
    assert checks[("/items/1/title", "value_in_text")]["status"] == "warn"  # invented
    assert checks[("/items/1/value", "value_in_text")]["status"] == "warn"
    # Thea points at the invented value on the review screen
    ctx = {
        "module": "capture",
        "screen": "review",
        "personId": person["id"],
        "entities": [{"type": "capture", "id": capture["id"]}],
        "field": {"name": "/items/1/title", "captureId": capture["id"]},
    }
    statements = cclient.post("/api/v1/thea/statements", json=ctx).json()["statements"]
    hints = [s for s in statements if s["kind"] == "pruefhinweis"]
    assert hints and "Erfundener Termin" in hints[0]["text"] and hints[0]["target"]["type"] == "capture_field"
    assert hints[0]["sources"][0]["kind"] == "entry"
    usage = cclient.get("/api/v1/ai/usage").json()["items"]
    assert usage[0]["purpose"] == "extract" and usage[0]["operation"] == "extract"


def test_review_confirm_correct_apply_and_learn(cclient: TestClient) -> None:
    person = create_person(cclient)
    doc = document(cclient, person["id"])
    add_local_provider(cclient)
    with FakeLLM(openai_reply(json.dumps(GOOD))).installed():
        capture = cclient.post(
            "/api/v1/capture/extract", json={"documentId": doc["id"], "kind": "learning.entries"}
        ).json()
        run_jobs(cclient)
    reviewed = cclient.put(f"/api/v1/capture/{capture['id']}/review", json={"confirmed": ["/items/0/title", "bad"]})
    assert reviewed.json()["confirmed"] == ["/items/0/title"]
    corrected = {"items": [{"title": "Kontrolltermin Praxis", "entry_date": "2026-03-12", "value": 1.5}]}
    updated = cclient.put(f"/api/v1/capture/{capture['id']}/payload", json={"payload": corrected}).json()
    assert updated["status"] == "review"
    applied = cclient.post(f"/api/v1/capture/{capture['id']}/apply").json()
    assert applied["status"] == "applied" and applied["appliedRefs"][0]["type"] == "template_entry"
    assert LEARNED == [("Kontrolltermin", "Kontrolltermin Praxis")]


def test_invalid_model_output_gets_repair_round_then_error(cclient: TestClient) -> None:
    person = create_person(cclient)
    doc = document(cclient, person["id"])
    add_local_provider(cclient)
    broken = {"items": [{"title": "Kontrolltermin"}]}  # entry_date missing
    fake = FakeLLM(openai_reply(json.dumps(broken)))
    with fake.installed():
        capture = cclient.post(
            "/api/v1/capture/extract", json={"documentId": doc["id"], "kind": "template.entries"}
        ).json()
        run_jobs(cclient)
    assert len(fake.content_requests) == 2  # one repair round
    assert "passt nicht zum Schema" in fake.bodies()[1]["messages"][-1]["content"]
    result = cclient.get(f"/api/v1/capture/{capture['id']}").json()
    assert result["status"] == "error" and result["error"] == "invalid_payload" and result["payload"] == broken
    fixed = cclient.put(f"/api/v1/capture/{capture['id']}/payload", json={"payload": GOOD}).json()
    assert fixed["status"] == "review"


def test_scan_without_vision_or_text_fails_clearly_and_uses_vision_when_available(cclient: TestClient) -> None:
    person = create_person(cclient)
    doc = document(cclient, person["id"], make_scanned_pdf())
    add_local_provider(cclient, supportsVision=False)
    response = cclient.post("/api/v1/capture/extract", json={"documentId": doc["id"], "kind": "template.entries"})
    assert response.status_code == 409 and response.json()["detail"]["code"] == "no_usable_text"
    add_local_provider(cclient, name="Vision", model="vision-model", supportsVision=True, isDefault=False)
    cclient.put("/api/v1/ai/settings", json={"taskProviders": {"vision": None}})
    fake = FakeLLM(openai_reply(json.dumps(GOOD)))
    with fake.installed():
        capture = cclient.post(
            "/api/v1/capture/extract", json={"documentId": doc["id"], "kind": "template.entries"}
        ).json()
        assert capture["strategy"] == "vision" and capture["method"] == "vision"
        run_jobs(cclient)
    content = fake.bodies()[0]["messages"][-1]["content"]
    assert any(part.get("type") == "image_url" for part in content)
    result = cclient.get(f"/api/v1/capture/{capture['id']}").json()
    assert result["status"] == "review"
    # no text to compare with: value_in_text is skipped, nothing is marked as verified
    assert not [c for c in result["checks"] if c["rule"] == "value_in_text"]


def test_page_images_always_go_along_with_the_text_when_a_vision_model_may(cclient: TestClient) -> None:
    person = create_person(cclient)
    doc = document(cclient, person["id"])  # a PDF with a text layer
    add_local_provider(cclient, supportsVision=True)
    fake = FakeLLM(openai_reply(json.dumps(GOOD)))
    with fake.installed():
        capture = cclient.post(
            "/api/v1/capture/extract", json={"documentId": doc["id"], "kind": "template.entries"}
        ).json()
        assert capture["strategy"] == "vision"
        run_jobs(cclient)
    content = fake.bodies()[0]["messages"][-1]["content"]
    assert any(part.get("type") == "image_url" for part in content)
    text = " ".join(part.get("text", "") for part in content if part.get("type") == "text")
    assert "Maßgeblich ist, was auf den Bildern steht" in text
    assert "Text der Seiten aus der Datei" in text and "Kontrolltermin am 12.03.2026" in text
    result = cclient.get(f"/api/v1/capture/{capture['id']}").json()
    # the text is still there to compare with
    assert [c["status"] for c in result["checks"] if c["rule"] == "value_in_text"]


def _images_named(node: Any) -> Any:
    """A vendor body with every image's data replaced by one name (the preview shows a checksum instead)."""
    if isinstance(node, dict):
        if node.get("type") == "base64" and "data" in node:
            return {**node, "data": "<Bild>"}
        return {key: _images_named(value) for key, value in node.items()}
    if isinstance(node, list):
        return [_images_named(item) for item in node]
    return node


def test_cloud_extraction_needs_confirmed_preview(cclient: TestClient) -> None:
    person = create_person(cclient)
    doc = document(cclient, person["id"])
    add_cloud_provider(cclient)
    blocked = cclient.post("/api/v1/capture/extract", json={"documentId": doc["id"], "kind": "template.entries"})
    assert blocked.status_code == 403 and blocked.json()["detail"]["code"] == "local_only"
    set_local_only(cclient, False)
    needs = cclient.post("/api/v1/capture/extract", json={"documentId": doc["id"], "kind": "template.entries"})
    assert needs.status_code == 428
    preview = cclient.post(
        "/api/v1/capture/extract/preview", json={"documentId": doc["id"], "kind": "template.entries"}
    )
    assert preview.status_code == 201, preview.text
    data = preview.json()
    # Claude reads images: the page images go along with the text; the preview shows both
    assert data["strategy"] == "vision" and data["preview"]["provider"]["kind"] == "anthropic"
    assert "Kontrolltermin" in data["preview"]["messages"][0]["text"]
    fake = FakeLLM({"content": [{"type": "text", "text": json.dumps(GOOD)}], "stop_reason": "end_turn"})
    with fake.installed():
        other_doc = document(cclient, person["id"], make_pdf([["Anderes Dokument mit genug Text für die Prüfung"]]))
        mismatch = cclient.post(
            "/api/v1/capture/extract",
            json={
                "documentId": other_doc["id"],
                "kind": "template.entries",
                "previewId": data["preview"]["id"],
                "previewSha256": data["preview"]["sha256"],
            },
        )
        assert mismatch.status_code == 409
        started = cclient.post(
            "/api/v1/capture/extract",
            json={
                "documentId": doc["id"],
                "kind": "template.entries",
                "previewId": data["preview"]["id"],
                "previewSha256": data["preview"]["sha256"],
            },
        )
        assert started.status_code == 202, started.text
        run_jobs(cclient)
    assert len(fake.content_requests) == 1
    # exactly the confirmed package was sent; the preview names images by checksum instead of their bytes
    assert _images_named(json.loads(fake.content_requests[0].content)) == _images_named(
        json.loads(data["preview"]["payloadText"])
    )
    result = cclient.get(f"/api/v1/capture/{started.json()['id']}").json()
    assert result["status"] == "review" and result["model"] == "claude-sonnet-5-5"


def test_provider_failure_marks_error_after_retries(cclient: TestClient) -> None:
    import httpx

    person = create_person(cclient)
    doc = document(cclient, person["id"])
    add_local_provider(cclient)
    with FakeLLM(httpx.Response(404)).installed():
        capture = cclient.post(
            "/api/v1/capture/extract", json={"documentId": doc["id"], "kind": "template.entries"}
        ).json()
        run_jobs(cclient)
    result = cclient.get(f"/api/v1/capture/{capture['id']}").json()
    assert result["status"] == "error" and result["error"] == "provider_http_404"
    with FakeLLM(openai_reply(json.dumps(GOOD))).installed():
        retried = cclient.post(f"/api/v1/capture/{capture['id']}/retry")
        assert retried.status_code == 202
        run_jobs(cclient)
    assert cclient.get(f"/api/v1/capture/{capture['id']}").json()["status"] == "review"


def test_access_and_counts(cclient: TestClient) -> None:
    person = create_person(cclient)
    doc = document(cclient, person["id"])
    cclient.post("/api/v1/auth/users", json={"username": "mitglied", "password": PASSWORD, "role": "member"})
    member = TestClient(cclient.app, base_url=ORIGIN, headers={"Origin": ORIGIN})
    member.post("/api/v1/auth/login", json={"username": "mitglied", "password": PASSWORD})
    denied = member.post("/api/v1/capture/extract", json={"documentId": doc["id"], "kind": "template.entries"})
    assert denied.status_code == 403
    manual = cclient.post(
        "/api/v1/capture",
        json={"personId": person["id"], "kind": "template.entries", "payload": GOOD, "documentId": doc["id"]},
    ).json()
    assert manual["status"] == "review"
    assert any(c["rule"] == "value_in_text" for c in manual["checks"])
    counts = cclient.get("/api/v1/capture/counts").json()
    assert counts == {"review": 1, "extracting": 0, "error": 0}
    assert member.get("/api/v1/capture/counts").json()["review"] == 0
    statements = cclient.post("/api/v1/thea/statements", json={"module": "capture", "screen": "list"}).json()
    assert any("wartet auf Prüfung" in s["text"] for s in statements["statements"])
    required = cclient.post(
        "/api/v1/capture",
        json={
            "personId": person["id"],
            "kind": "template.entries",
            "payload": {"items": [{"title": " ", "entry_date": "2026-01-01"}]},
        },
    ).json()
    assert any(c["rule"] == "required" and c["status"] == "fail" for c in required["checks"])
    member.close()


def test_capture_demo_seed_runs_on_empty_db(cclient: TestClient) -> None:
    import datetime

    from app.core.capture.demo import seed_demo

    person = create_person(cclient)
    with cclient.app.state.db.session() as session:  # type: ignore[attr-defined]
        seed_demo(session, {"mara": person["id"]}, datetime.date(2026, 12, 3))
        session.rollback()
    from app.core.ai.demo import seed_demo as ai_seed

    with cclient.app.state.db.session() as session:  # type: ignore[attr-defined]
        ai_seed(session, {"mara": person["id"]}, datetime.date(2026, 12, 3))
        session.commit()
    providers = cclient.get("/api/v1/ai/providers").json()
    assert providers[0]["isLocal"] is True and providers[0]["enabled"] is False
