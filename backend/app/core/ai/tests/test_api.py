"""AI API: provider CRUD (keys never returned), "Nur lokal" enforcement, egress preview hash enforcement, usage."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.core.ai.tests.fakes import (
    FakeLLM,
    add_cloud_provider,
    add_local_provider,
    anthropic_reply,
    openai_reply,
    set_local_only,
)

MESSAGE = {"role": "user", "content": "Synthetische Testfrage"}


def preview_body(person_id: str | None = None, **extra: object) -> dict:
    return {"purpose": "imaging.slices", "personId": person_id, "task": "chat", "messages": [MESSAGE], **extra}


def test_provider_crud_never_returns_keys(admin_client: TestClient, member_client: TestClient) -> None:
    created = add_cloud_provider(admin_client)
    assert created["isLocal"] is False and created["baseUrl"] is None
    assert created["keySet"] is True and created["keySource"] == "stored" and created["keyHint"] == "1234"
    raw = json.dumps(admin_client.get("/api/v1/ai/providers").json())
    assert "sk-test" not in raw and "apiKeyEncrypted" not in raw
    updated = admin_client.patch(
        f"/api/v1/ai/providers/{created['id']}", json={"clearApiKey": True, "model": "claude-opus-5-5"}
    )
    assert updated.json()["keySet"] is False and updated.json()["model"] == "claude-opus-5-5"
    local = add_local_provider(admin_client, baseUrl="http://192.168.178.20:1234/v1")
    assert local["isLocal"] is True
    public = admin_client.patch(f"/api/v1/ai/providers/{local['id']}", json={"baseUrl": "https://llm.example.org/v1"})
    assert public.json()["isLocal"] is False  # a public host is cloud, whatever the kind
    bad = admin_client.post(
        "/api/v1/ai/providers", json={"name": "x", "kind": "openai_compatible", "model": "m", "baseUrl": "ftp://x"}
    )
    assert bad.status_code == 400 and bad.json()["detail"]["code"] == "invalid_base_url"
    # members can read but not configure
    assert member_client.get("/api/v1/ai/providers").status_code == 200
    assert (
        member_client.post("/api/v1/ai/providers", json={"name": "x", "kind": "anthropic", "model": "m"}).status_code
        == 403
    )
    assert admin_client.delete(f"/api/v1/ai/providers/{local['id']}").status_code == 204


def test_env_key_is_detected_but_not_shown(admin_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GA_OPENAI_API_KEY", "sk-env-secret-5678")
    created = admin_client.post(
        "/api/v1/ai/providers", json={"name": "OpenAI", "kind": "openai", "model": "gpt-test"}
    ).json()
    assert created["keySet"] is True and created["keySource"] == "env" and created["keyHint"] is None
    assert created["keyEnv"] == "GA_OPENAI_API_KEY"


def test_local_only_is_enforced_server_side(admin_client: TestClient, person: dict) -> None:
    add_cloud_provider(admin_client)
    status = admin_client.get("/api/v1/thea/status").json()
    assert status["ai"] == "gesperrt" and status["localOnly"]["global"] is True  # GA_LOCAL_ONLY default
    response = admin_client.post("/api/v1/ai/preview", json=preview_body(person["id"]))
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "local_only" and response.json()["detail"]["scope"] == "global"
    set_local_only(admin_client, False)
    assert admin_client.post("/api/v1/ai/preview", json=preview_body(person["id"])).status_code == 201
    admin_client.patch(f"/api/v1/persons/{person['id']}", json={"localOnly": True})
    response = admin_client.post("/api/v1/ai/preview", json=preview_body(person["id"]))
    assert response.status_code == 403 and response.json()["detail"]["scope"] == "person"
    assert response.json()["detail"]["personName"] == person["displayName"]
    # local providers stay allowed under "Nur lokal"
    set_local_only(admin_client, True)
    add_local_provider(admin_client)
    assert admin_client.post("/api/v1/ai/preview", json=preview_body(person["id"])).status_code == 201


def test_cloud_run_requires_preview_and_sends_exactly_the_stored_payload(
    admin_client: TestClient, person: dict
) -> None:
    add_cloud_provider(admin_client)
    set_local_only(admin_client, False)
    direct = admin_client.post("/api/v1/ai/run", json={"request": preview_body(person["id"])})
    assert direct.status_code == 428 and direct.json()["detail"]["code"] == "preview_required"

    preview = admin_client.post("/api/v1/ai/preview", json=preview_body(person["id"], system="Antworte kurz.")).json()
    assert preview["requiresConfirmation"] is True and preview["provider"]["host"] == "api.anthropic.com"
    assert preview["messages"] == [{"role": "user", "text": "Synthetische Testfrage"}]
    assert "sk-test" not in json.dumps(preview)

    fake = FakeLLM(anthropic_reply("Antwort aus der Cloud"))
    with fake.installed():
        wrong = admin_client.post("/api/v1/ai/run", json={"previewId": preview["id"], "sha256": "0" * 64})
        assert wrong.status_code == 409 and wrong.json()["detail"]["code"] == "preview_stale"
        assert fake.content_requests == []
        ok = admin_client.post("/api/v1/ai/run", json={"previewId": preview["id"], "sha256": preview["sha256"]})
        assert ok.status_code == 200, ok.text
        assert ok.json()["text"] == "Antwort aus der Cloud"
        sent = fake.content_requests[0].content.decode()
        assert json.loads(sent) == json.loads(preview["payloadText"])  # no images: display payload == body
        again = admin_client.post("/api/v1/ai/run", json={"previewId": preview["id"], "sha256": preview["sha256"]})
        assert again.status_code == 409
    assert len(fake.content_requests) == 1
    usage = admin_client.get("/api/v1/ai/usage").json()
    assert (
        usage["total"] == 1 and usage["items"][0]["status"] == "ok" and usage["items"][0]["purpose"] == "imaging.slices"
    )
    assert "Synthetische" not in json.dumps(usage)


def test_preview_is_bound_to_user_and_expires(
    admin_client: TestClient, member_client: TestClient, person: dict, grant
) -> None:
    add_cloud_provider(admin_client)
    set_local_only(admin_client, False)
    preview = admin_client.post("/api/v1/ai/preview", json=preview_body(person["id"])).json()
    grant(person["id"], "read")
    stolen = member_client.post("/api/v1/ai/run", json={"previewId": preview["id"], "sha256": preview["sha256"]})
    assert stolen.status_code == 409
    from datetime import timedelta

    from app.core.ai.models import AiEgress
    from app.db import utcnow

    db = admin_client.app.state.db  # type: ignore[attr-defined]
    with db.session() as session:
        row = session.get(AiEgress, preview["id"])
        row.expires_at = utcnow() - timedelta(minutes=1)
        session.commit()
    expired = admin_client.post("/api/v1/ai/run", json={"previewId": preview["id"], "sha256": preview["sha256"]})
    assert expired.status_code == 409 and expired.json()["detail"]["code"] == "preview_stale"


def test_preview_shows_image_thumbnails_and_hashes(admin_client: TestClient, person: dict) -> None:
    import base64
    import hashlib

    from tests.helpers import make_png

    add_cloud_provider(admin_client)
    set_local_only(admin_client, False)
    png = make_png(400, 300)
    image = {"mime": "image/png", "dataBase64": base64.b64encode(png).decode(), "label": "Schicht 12"}
    preview = admin_client.post("/api/v1/ai/preview", json=preview_body(person["id"], task="vision", images=[image]))
    assert preview.status_code == 201, preview.text
    data = preview.json()
    shown = data["images"][0]
    assert shown["sha256"] == hashlib.sha256(png).hexdigest() and shown["thumbnail"].startswith("data:image/jpeg")
    assert image["dataBase64"] not in data["payloadText"] and "Bild 1" in data["payloadText"]


def test_local_run_and_connection_test(admin_client: TestClient, person: dict) -> None:
    provider = add_local_provider(admin_client)
    fake = FakeLLM()
    with fake.installed():
        test = admin_client.post(f"/api/v1/ai/providers/{provider['id']}/test").json()
        assert test["ok"] is True and test["modelFound"] is True
        result = admin_client.post("/api/v1/ai/run", json={"request": preview_body(person["id"])})
        assert result.status_code == 200 and result.json()["text"] == "OK"
        models = admin_client.post(
            "/api/v1/ai/models", json={"kind": "openai_compatible", "baseUrl": "http://127.0.0.1:1234/v1"}
        )
        assert [m["id"] for m in models.json()["models"]] == ["local-model", "vision-model"]
    providers = admin_client.get("/api/v1/ai/providers").json()
    assert providers[0]["lastTestOk"] is True


def test_task_defaults(admin_client: TestClient) -> None:
    local = add_local_provider(admin_client, supportsVision=False)
    cloud = add_cloud_provider(admin_client, isDefault=False)
    settings = admin_client.get("/api/v1/ai/settings").json()
    assert settings["effective"]["chat"] == local["id"] and settings["effective"]["vision"] == cloud["id"]
    updated = admin_client.put("/api/v1/ai/settings", json={"taskProviders": {"thea": cloud["id"]}}).json()
    assert updated["effective"]["thea"] == cloud["id"] and updated["effective"]["extract"] == local["id"]
    bad = admin_client.put("/api/v1/ai/settings", json={"taskProviders": {"chat": "missing"}})
    assert bad.status_code == 400
    presets = {k["id"]: k for k in admin_client.get("/api/v1/ai/presets").json()}
    assert presets["anthropic"]["defaultModel"] == "claude-sonnet-5-5"
    assert set(presets["anthropic"]["suggestedModels"]) == {"claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"}


def test_ai_thea_provider_reports_status(admin_client: TestClient) -> None:
    ctx = {"module": "ai", "screen": "settings"}
    texts = [s["text"] for s in admin_client.post("/api/v1/thea/statements", json=ctx).json()["statements"]]
    assert any("kein Anbieter" in t for t in texts)
    add_cloud_provider(admin_client, apiKey=None)
    texts = [s["text"] for s in admin_client.post("/api/v1/thea/statements", json=ctx).json()["statements"]]
    assert any("Nur lokal" in t for t in texts) and any("API-Schlüssel" in t for t in texts)


def test_local_vision_text_source_transcribes_scans_only_when_enabled(admin_client: TestClient, person: dict) -> None:
    from tests.helpers import make_scanned_pdf, upload

    add_local_provider(admin_client, name="Vision lokal", model="vision-model", supportsVision=True)
    fake = FakeLLM(openai_reply("SCAN 123 Hämoglobin 14,2 g/dl"))
    runner = admin_client.app.state.job_runner  # type: ignore[attr-defined]
    with fake.installed():
        first = upload(admin_client, person["id"], make_scanned_pdf(), filename="scan1.pdf")["document"]
        runner.run_until_idle()
        assert fake.content_requests == []  # off by default
        admin_client.put("/api/v1/ai/settings", json={"visionOcr": True})
        second = upload(admin_client, person["id"], make_scanned_pdf() + b"\n%x", filename="scan2.pdf")["document"]
        runner.run_until_idle()
    assert admin_client.get(f"/api/v1/documents/{first['id']}").json()["textSource"] == "none"
    detail = admin_client.get(f"/api/v1/documents/{second['id']}").json()
    assert detail["textSource"] == "vision"
    text = admin_client.get(f"/api/v1/documents/{second['id']}/text").json()
    assert "14,2" in text["pages"][0]["text"]
    assert any(part.get("type") == "image_url" for part in fake.bodies()[0]["messages"][-1]["content"])


def test_vision_text_source_never_uses_cloud(admin_client: TestClient, person: dict) -> None:
    from tests.helpers import make_scanned_pdf, upload

    add_cloud_provider(admin_client)
    set_local_only(admin_client, False)
    admin_client.put("/api/v1/ai/settings", json={"visionOcr": True})
    fake = FakeLLM(anthropic_reply("Text"))
    with fake.installed():
        doc = upload(admin_client, person["id"], make_scanned_pdf(), filename="scan.pdf")["document"]
        admin_client.app.state.job_runner.run_until_idle()  # type: ignore[attr-defined]
    assert fake.content_requests == []
    assert admin_client.get(f"/api/v1/documents/{doc['id']}").json()["textSource"] == "none"
