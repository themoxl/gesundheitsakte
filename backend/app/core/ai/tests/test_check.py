"""„Modell prüfen“ with mocked HTTP, and the model per task with its vision warnings."""

from __future__ import annotations

import json
from typing import Any

import httpx
from fastapi.testclient import TestClient

from app.core.ai.tests.fakes import (
    FakeLLM,
    add_cloud_provider,
    add_local_provider,
    anthropic_reply,
    openai_reply,
    set_local_only,
)


def smart_reply(*, vision_text: str = "4711", json_status: int = 200) -> Any:
    """Answers the synthetic probes like a capable model would (synthetic content only)."""

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        last = body["messages"][-1]["content"]
        if isinstance(last, list):
            return httpx.Response(200, json=openai_reply(vision_text))
        if "response_format" in body and json_status != 200:
            return httpx.Response(json_status)
        if "ergebnis" in json.dumps(body, ensure_ascii=False):
            return httpx.Response(200, json=openai_reply('{"ergebnis": 12, "sicher": true}'))
        return httpx.Response(200, json=openai_reply("bereit", prompt_tokens=20, completion_tokens=2))

    return handler


def test_model_check_local_all_steps(admin_client: TestClient) -> None:
    provider = add_local_provider(admin_client, preset="lmstudio")
    fake = FakeLLM(smart_reply())
    with fake.installed():
        result = admin_client.post(f"/api/v1/ai/providers/{provider['id']}/check", json={}).json()
    steps = result["steps"]
    assert [steps[s]["status"] for s in ("reachable", "answer", "json", "vision")] == ["ok"] * 4
    assert steps["answer"]["answer"] == "bereit" and steps["answer"]["inputTokens"] == 20
    assert steps["json"]["detail"] == "native" and result["structured"] == "native"
    assert result["vision"] is True and result["model"] == "local-model"
    # the probe image is generated, never a document; nothing personal goes out
    vision_body = next(b for b in fake.bodies() if isinstance(b["messages"][-1]["content"], list))
    assert vision_body["messages"][-1]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")
    stored = admin_client.get("/api/v1/ai/providers").json()[0]
    assert stored["check"]["vision"] is True and stored["visionEffective"] is True and stored["lastTestOk"] is True
    usage = admin_client.get("/api/v1/ai/usage").json()["items"]
    assert {u["purpose"] for u in usage} == {"ai.model_check"} and len(usage) == 3


def test_model_check_step_by_step_and_fallbacks(admin_client: TestClient) -> None:
    provider = add_local_provider(admin_client, preset="lmstudio")
    url = f"/api/v1/ai/providers/{provider['id']}/check"
    with FakeLLM(smart_reply(vision_text="Ich sehe keine Zahl", json_status=400)).installed():
        first = admin_client.post(url, json={"steps": ["reachable"]}).json()
        assert list(first["steps"]) == ["reachable"]
        merged = admin_client.post(url, json={"steps": ["json"]}).json()
        assert merged["steps"]["json"]["detail"] == "prompt" and merged["structured"] == "prompt"
        assert set(merged["steps"]) == {"reachable", "json"}  # merged into the running check
        vision = admin_client.post(url, json={"steps": ["vision"]}).json()
    assert vision["steps"]["vision"]["status"] == "failed" and vision["steps"]["vision"]["code"] == "not_read"
    assert vision["vision"] is False
    with FakeLLM(lambda r: httpx.Response(503)).installed():
        down = admin_client.post(url, json={"steps": ["reachable", "answer"]}).json()
    assert down["steps"]["answer"]["status"] == "failed" and set(down["steps"]) == {"reachable", "answer"}


def test_model_check_cloud_needs_previews_and_respects_local_only(admin_client: TestClient) -> None:
    provider = add_cloud_provider(admin_client)
    url = f"/api/v1/ai/providers/{provider['id']}"
    blocked = admin_client.post(f"{url}/check/preview", json={})
    assert blocked.status_code == 403 and blocked.json()["detail"]["code"] == "local_only"
    set_local_only(admin_client, False)
    assert admin_client.post(f"{url}/check", json={"steps": ["answer"]}).status_code == 428
    preview = admin_client.post(f"{url}/check/preview", json={}).json()
    assert preview["requiresConfirmation"] is True
    assert [s["step"] for s in preview["steps"]] == ["answer", "json", "vision"]
    texts = [m["text"] for s in preview["steps"] for m in s["preview"]["messages"]]
    assert texts[0] == "Antworte nur mit dem Wort: bereit" and "7 plus 5" in texts[1]
    assert preview["steps"][2]["preview"]["images"][0]["thumbnail"].startswith("data:image/jpeg")
    fake = FakeLLM(anthropic_reply("bereit"))
    confirmations = [
        {"step": s["step"], "previewId": s["preview"]["id"], "sha256": s["preview"]["sha256"]} for s in preview["steps"]
    ]
    with fake.installed():
        result = admin_client.post(f"{url}/check", json={"steps": ["answer"], "confirmations": confirmations[:1]})
        assert result.status_code == 200 and result.json()["steps"]["answer"]["status"] == "ok"
        stale = admin_client.post(f"{url}/check", json={"steps": ["answer"], "confirmations": confirmations[:1]})
        # a confirmation for another step does not count
        swapped = admin_client.post(
            f"{url}/check", json={"steps": ["vision"], "confirmations": [{**confirmations[1], "step": "vision"}]}
        )
    assert stale.status_code == 409 and swapped.status_code == 409  # a preview is sent once, for its own step
    assert len(fake.content_requests) == 1
    sent = json.loads(fake.content_requests[0].content.decode())
    assert sent["messages"][0]["content"] == "Antworte nur mit dem Wort: bereit"
    assert fake.content_requests[0].headers["x-api-key"] == "sk-test-0000000000001234"


def test_task_assignment_warns_about_vision(admin_client: TestClient) -> None:
    text = add_local_provider(admin_client, name="Nur Text", supportsVision=False)
    vision = add_local_provider(
        admin_client, name="Bild lokal", model="vision-model", supportsVision=True, isDefault=False
    )
    response = admin_client.put(
        "/api/v1/ai/settings", json={"taskProviders": {"images": text["id"], "ocr": vision["id"], "thea": text["id"]}}
    )
    tasks = {t["task"]: t for t in response.json()["tasks"]}
    assert [t["task"] for t in response.json()["tasks"]] == ["thea", "extract", "vision", "images", "ocr", "chat"]
    assert tasks["images"]["needsVision"] and tasks["images"]["warning"] == "no_vision"
    assert tasks["images"]["providerId"] == text["id"] and tasks["images"]["effectiveId"] == vision["id"]
    assert tasks["ocr"]["warning"] is None and tasks["ocr"]["localOnly"] is True
    assert tasks["thea"]["warning"] is None and not tasks["thea"]["needsVision"]
    # a failed vision check overrides the declared capability
    with FakeLLM(smart_reply(vision_text="keine Ahnung")).installed():
        admin_client.post(f"/api/v1/ai/providers/{vision['id']}/check", json={"steps": ["vision"]})
    tasks = {t["task"]: t for t in admin_client.get("/api/v1/ai/settings").json()["tasks"]}
    assert tasks["ocr"]["warning"] == "vision_failed" and tasks["images"]["effectiveId"] is None
    # cloud for background OCR, disabled providers
    cloud = add_cloud_provider(admin_client, isDefault=False)
    admin_client.patch(f"/api/v1/ai/providers/{text['id']}", json={"enabled": False})
    tasks = {
        t["task"]: t
        for t in admin_client.put(
            "/api/v1/ai/settings", json={"taskProviders": {"ocr": cloud["id"], "thea": text["id"]}}
        ).json()["tasks"]
    }
    assert tasks["ocr"]["warning"] == "cloud_background" and tasks["thea"]["warning"] == "provider_disabled"
    extract = admin_client.put("/api/v1/ai/settings", json={"taskProviders": {"extract": cloud["id"]}}).json()
    assert {t["task"]: t for t in extract["tasks"]}["extract"]["warning"] == "local_only_blocked"


def test_imaging_and_ecg_use_the_images_task(admin_client: TestClient) -> None:
    from app.core.ai.service import config_for

    text = add_local_provider(admin_client, name="Text", supportsVision=False)
    scans = add_local_provider(admin_client, name="Scans", model="vision-model", supportsVision=True, isDefault=False)
    pictures = add_local_provider(admin_client, name="Bilder", model="vision-2", supportsVision=True, isDefault=False)
    admin_client.put("/api/v1/ai/settings", json={"taskProviders": {"vision": scans["id"], "images": pictures["id"]}})
    app = admin_client.app
    with app.state.db.session() as session:  # type: ignore[attr-defined]
        assert config_for(session, "images").id == pictures["id"]  # type: ignore[union-attr]
        assert config_for(session, "vision").id == scans["id"]  # type: ignore[union-attr]
        assert config_for(session, "ocr").id == scans["id"]  # type: ignore[union-attr]  # falls back to vision
        assert config_for(session, "extract").id == text["id"]  # type: ignore[union-attr]
