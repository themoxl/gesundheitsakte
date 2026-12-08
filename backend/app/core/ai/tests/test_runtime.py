"""Runtime behaviour at Provider-Oberflaeche level: streaming with an inactivity timeout, loop guard, reasoning setting
(never dropped silently), and the per-provider limit of parallel requests across threads."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.ai import slots
from app.core.ai.contract import AiMessage, ProviderError
from app.core.ai.http import find_loop, use_transport
from app.core.ai.providers import OpenAICompatibleProvider
from app.core.ai.tests.fakes import FakeLLM, add_local_provider, openai_reply

MESSAGES = [AiMessage(role="user", content="Synthetische Frage")]


def provider(**extra: Any) -> OpenAICompatibleProvider:
    options: dict[str, Any] = {
        "name": "LM",
        "model": "local-model",
        "base_url": "http://127.0.0.1:1234/v1",
        "is_local": True,
        "preset": "lmstudio",
        **extra,
    }
    return OpenAICompatibleProvider(**options)


def sse(*events: dict[str, Any], done: bool = True) -> httpx.Response:
    lines = [f"data: {json.dumps(e)}\n\n" for e in events]
    if done:
        lines.append("data: [DONE]\n\n")
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, content="".join(lines).encode())


def delta(content: str | None = None, reasoning: str | None = None, finish: str | None = None) -> dict[str, Any]:
    piece: dict[str, Any] = {}
    if content is not None:
        piece["content"] = content
    if reasoning is not None:
        piece["reasoning_content"] = reasoning
    return {"choices": [{"index": 0, "delta": piece, "finish_reason": finish}]}


def test_streamed_answer_is_assembled_without_reasoning() -> None:
    usage = {"prompt_tokens": 9, "completion_tokens": 30, "completion_tokens_details": {"reasoning_tokens": 21}}
    fake = FakeLLM(
        sse(
            delta(reasoning="Ich überlege "),
            delta(reasoning="kurz."),
            delta(content="Hallo "),
            delta(content="Welt", finish="stop"),
            {"choices": [], "usage": usage},
        )
    )
    with fake.installed():
        result = asyncio.run(provider(stream=True).chat(MESSAGES))
    body = fake.bodies()[0]
    assert body["stream"] is True and body["stream_options"] == {"include_usage": True}
    assert result.text == "Hallo Welt" and result.usage.reasoning_tokens == 21 and result.usage.output_tokens == 30


def test_stream_requested_but_server_answers_plain_json() -> None:
    with FakeLLM(openai_reply("klassisch")).installed():
        assert asyncio.run(provider(stream=True).chat(MESSAGES)).text == "klassisch"


def test_inactivity_timeout_not_total_time() -> None:
    def silent(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("no bytes", request=request)

    with FakeLLM(silent).installed(), pytest.raises(ProviderError) as exc:
        asyncio.run(provider(stream=True, timeout=7).chat(MESSAGES))
    assert exc.value.code == "idle_timeout" and "7 s" in exc.value.message


def test_loop_guard_hangs_up() -> None:
    block = "Ich prüfe das noch einmal genau. "
    assert find_loop(block * 8) == len(block) and find_loop("eine ganz normale Antwort ohne Wiederholung") is None
    events = [delta(reasoning=block) for _ in range(80)]
    with FakeLLM(sse(*events, done=False)).installed(), pytest.raises(ProviderError) as exc:
        asyncio.run(provider(stream=True).chat(MESSAGES))
    assert exc.value.code == "model_loop" and "Denken" in exc.value.message


def test_exhausted_budget_is_an_error_not_an_empty_answer() -> None:
    reply = {"choices": [{"message": {"role": "assistant", "content": ""}, "finish_reason": "length"}]}
    with FakeLLM(reply).installed(), pytest.raises(ProviderError) as exc:
        asyncio.run(provider().chat(MESSAGES))
    assert exc.value.code == "output_limit"


def test_reasoning_setting_goes_out_and_rejection_is_visible() -> None:
    fake = FakeLLM(openai_reply('{"a": 1}'))
    with fake.installed():
        asyncio.run(provider(reasoning="off").chat(MESSAGES))
        asyncio.run(provider(reasoning="on").chat(MESSAGES))
        asyncio.run(provider(reasoning="high").extract(MESSAGES, {"type": "object"}))
        asyncio.run(provider().chat(MESSAGES))
    bodies = fake.bodies()
    assert bodies[0]["reasoning_effort"] == "none" and bodies[1]["reasoning_effort"] == "medium"
    assert bodies[2]["reasoning_effort"] == "high" and bodies[2]["temperature"] == 0.6  # thinking: never 0
    assert "reasoning_effort" not in bodies[3]
    rejected = FakeLLM(httpx.Response(400, text="unsupported reasoning_effort"))
    with rejected.installed(), pytest.raises(ProviderError) as exc:
        asyncio.run(provider(reasoning="high").chat(MESSAGES))
    assert exc.value.code == "reasoning_rejected" and "Hoch" in exc.value.message
    assert all(b.get("reasoning_effort") == "high" for b in rejected.bodies())  # never retried without it


def test_reasoning_is_stored_per_provider_and_used(admin_client: TestClient, person: dict) -> None:
    created = add_local_provider(admin_client, preset="lmstudio", reasoning="low", parallelRequests=2)
    assert created["reasoning"] == "low" and created["parallelRequests"] == 2
    fake = FakeLLM()
    with fake.installed():
        response = admin_client.post(
            "/api/v1/ai/run",
            json={
                "request": {
                    "purpose": "test.run",
                    "personId": person["id"],
                    "messages": [{"role": "user", "content": "x"}],
                }
            },
        )
    assert response.status_code == 200
    body = fake.bodies()[0]
    assert body["reasoning_effort"] == "low" and body["stream"] is True  # local presets stream
    cloud = admin_client.post(
        "/api/v1/ai/providers",
        json={"name": "C", "preset": "anthropic", "model": "claude-sonnet-5-5", "reasoning": "high"},
    ).json()
    assert cloud["reasoning"] is None  # Anthropic offers no reasoning setting here


def test_parallel_requests_are_limited_per_provider() -> None:
    slots.reset()
    active = 0
    seen_max = 0
    lock = threading.Lock()

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal active, seen_max
        with lock:
            active += 1
            seen_max = max(seen_max, active)
        await asyncio.sleep(0.05)
        with lock:
            active -= 1
        return httpx.Response(200, json=openai_reply("ok"))

    async def many(p: OpenAICompatibleProvider, count: int) -> None:
        await asyncio.gather(*(p.chat(MESSAGES) for _ in range(count)))

    with use_transport(httpx.MockTransport(handler)):
        asyncio.run(many(provider(config_id="gate-a", parallel_requests=2), 6))
        assert seen_max == 2 and slots.peak("gate-a") == 2 and slots.in_flight("gate-a") == 0
        # the limit holds across threads (request handlers + job worker, each with its own event loop)
        seen_max = 0
        threads = [
            threading.Thread(target=lambda: asyncio.run(many(provider(config_id="gate-b", parallel_requests=1), 2)))
            for _ in range(3)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert seen_max == 1 and slots.peak("gate-b") == 1


def test_cancelled_waiter_does_not_leak_a_slot() -> None:
    slots.reset()

    async def scenario() -> None:
        async with slots.request_slot("gate-c", 1):
            waiter = asyncio.create_task(_hold("gate-c"))
            await asyncio.sleep(0.1)
            waiter.cancel()
            with pytest.raises(asyncio.CancelledError):
                await waiter
        await asyncio.sleep(0.4)  # the waiting thread notices the cancellation

    asyncio.run(scenario())
    assert slots.in_flight("gate-c") == 0
    started = time.monotonic()
    asyncio.run(_hold("gate-c"))
    assert time.monotonic() - started < 1


async def _hold(key: str) -> None:
    async with slots.request_slot(key, 1):
        await asyncio.sleep(0)


def _scanned_pages(count: int) -> bytes:
    """A synthetic scan with several image-only pages."""
    import io

    from PIL import Image, ImageDraw
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    for page in range(count):
        image = Image.new("RGB", (300, 400), "white")
        ImageDraw.Draw(image).text((20, 20), f"SEITE {page + 1}", fill="black")
        pdf.drawImage(ImageReader(image), 0, 0, width=A4[0], height=A4[1])
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def test_vision_ocr_pages_respect_the_limit(admin_client: TestClient, person: dict) -> None:
    from tests.helpers import upload

    created = add_local_provider(
        admin_client, name="Vision", model="vision-model", supportsVision=True, parallelRequests=2
    )
    admin_client.put("/api/v1/ai/settings", json={"visionOcr": True, "taskProviders": {"ocr": created["id"]}})
    slots.reset()
    calls: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(404)
        calls.append(request.url.path)
        await asyncio.sleep(0.05)
        return httpx.Response(200, json=openai_reply("SYNTHETISCHE SEITE"))

    runner = admin_client.app.state.job_runner  # type: ignore[attr-defined]
    with use_transport(httpx.MockTransport(handler)):
        doc = upload(admin_client, person["id"], _scanned_pages(3), filename="scan3.pdf")["document"]
        runner.run_until_idle()
    assert admin_client.get(f"/api/v1/documents/{doc['id']}").json()["textSource"] == "vision"
    assert len(calls) == 3 and slots.peak(created["id"]) == 2
