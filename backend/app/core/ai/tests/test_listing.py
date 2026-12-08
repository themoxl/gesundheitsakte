"""Model discovery with capabilities: parsers against recorded synthetic JSON (``fixtures/``) and the reader order
behind ``httpx.MockTransport``. No network, no real data."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.ai.contract import ProviderError
from app.core.ai.http import use_transport
from app.core.ai.providers import AnthropicProvider, AzureProvider, OpenAICompatibleProvider, OpenAIProvider
from app.core.ai.providers.listing import (
    parse_anthropic,
    parse_azure,
    parse_lmstudio,
    parse_lmstudio_v0,
    parse_ollama,
    parse_openai,
)

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def local(preset: str, base_url: str) -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(name=preset, model="m", base_url=base_url, is_local=True, preset=preset)


def test_lmstudio_native_listing_reads_loaded_state_window_and_capabilities() -> None:
    models = {m.id: m for m in parse_lmstudio(fixture("lmstudio_v1_models.json")) or []}
    vision = models["test/vision-chat-8b"]
    assert vision.loaded is True and vision.context_length == 32768 and vision.max_context_length == 131072
    assert vision.vision is True and vision.tools is True and vision.parallel == 4
    assert vision.reasoning == ["off", "on"] and vision.reasoning_default == "on" and vision.thinking is True
    assert vision.details == "8B · Q4_K_M" and vision.note is None and vision.chat_capable
    text = models["test/text-only-4b"]  # listed twice: the entry with capabilities wins
    assert text.loaded is False and text.context_length is None and text.max_context_length == 40960
    assert text.vision is False and text.reasoning == ["off", "low", "medium", "high"]
    assert text.note and "JIT" in text.note
    # several loaded instances: their windows are never summed, each instance is its own entry
    assert models["test/twin"].context_length == 8192
    assert models["test/twin:2"].context_length == 16384 and models["test/twin:2"].parallel == 2
    embed = models["text-embedding-synthetic"]
    assert embed.type == "embedding" and not embed.chat_capable and embed.note is None
    assert parse_lmstudio({"data": []}) is None


def test_lmstudio_v0_listing() -> None:
    models = {m.id: m for m in parse_lmstudio_v0(fixture("lmstudio_v0_models.json")) or []}
    assert models["old-vlm"].vision is True and models["old-vlm"].loaded and models["old-vlm"].context_length == 8192
    assert models["old-llm"].loaded is False and models["old-llm"].tools is True and models["old-llm"].note
    assert models["old-embed"].type == "embedding"
    assert parse_lmstudio_v0({"data": [{"id": "plain-openai-list"}]}) is None


def test_ollama_listing_combines_tags_ps_and_show() -> None:
    models = {
        m.id: m
        for m in parse_ollama(fixture("ollama_tags.json"), fixture("ollama_ps.json"), fixture("ollama_show.json")) or []
    }
    chat = models["synth-chat:8b"]
    assert chat.loaded is True and chat.context_length == 8192 and chat.max_context_length == 40960
    assert chat.type == "llm" and chat.tools is True and chat.thinking is True and chat.vision is False
    assert chat.details == "8.2B · Q4_K_M"
    vision = models["synth-vision:7b"]
    assert vision.type == "vlm" and vision.vision is True and vision.loaded is False and vision.note
    assert models["synth-embed:latest"].type == "embedding"
    # without /api/show (older Ollama) capabilities stay unknown - never guessed
    bare = {m.id: m for m in parse_ollama(fixture("ollama_tags.json"), None) or []}
    assert bare["synth-vision:7b"].vision is None and bare["synth-vision:7b"].type == "unknown"


def test_openai_compatible_listings_read_windows_only_when_named() -> None:
    cloud, any_window = parse_openai(fixture("openai_models.json"), cloud=True) or ([], False)
    kinds = {m.id: m.type for m in cloud}
    assert kinds == {
        "gpt-synthetic-1": "llm",
        "gpt-synthetic-1-mini": "llm",
        "text-embedding-3-small": "embedding",
        "whisper-1": "other",
        "dall-e-3": "other",
    }
    assert any_window is False and all(m.vision is None for m in cloud)
    vllm, window = parse_openai(fixture("vllm_models.json")) or ([], False)
    assert window and vllm[0].context_length == 65536
    llamacpp, _ = parse_openai(fixture("llamacpp_models.json")) or ([], False)
    assert llamacpp[0].context_length == 16384  # the loaded window, not the trained one


def test_anthropic_and_azure_listings() -> None:
    claude = {m.id: m for m in parse_anthropic(fixture("anthropic_models.json")) or []}
    sonnet = claude["claude-sonnet-5-5"]
    assert sonnet.display_name == "Claude Sonnet 5.5" and sonnet.context_length == 1_000_000
    assert sonnet.output_limit == 64000 and sonnet.vision is True
    assert claude["claude-haiku-5-5"].thinking is True
    azure = {m.id: m for m in parse_azure(fixture("azure_deployments.json")) or []}
    assert azure["chat-prod"].details == "gpt-synthetic-1" and azure["chat-prod"].loaded is True
    assert azure["embed"].type == "embedding" and azure["chat-new"].loaded is False and azure["chat-new"].note


def _router(routes: dict[str, Any], seen: list[httpx.Request] | None = None) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        key = f"{request.method} {request.url.path}"
        reply = routes.get(key)
        if reply is None:
            return httpx.Response(404)
        if callable(reply):
            answer = reply(request)
            assert isinstance(answer, httpx.Response)
            return answer
        return httpx.Response(200, json=reply)

    return httpx.MockTransport(handler)


def test_readers_lmstudio_native_first_then_openai_fallback() -> None:
    with use_transport(_router({"GET /api/v1/models": fixture("lmstudio_v1_models.json")})):
        listing = asyncio.run(local("lmstudio", "http://127.0.0.1:1234/v1").model_listing())
    assert listing.source == "LM Studio /api/v1/models" and len(listing.models) == 5
    # a server without the native API (stand-in, vLLM): the OpenAI list answers
    with use_transport(_router({"GET /v1/models": fixture("vllm_models.json")})):
        listing = asyncio.run(local("custom", "http://127.0.0.1:8000/v1").model_listing())
    assert listing.source == "/v1/models" and listing.models[0].context_length == 65536


def test_ollama_reader_uses_the_server_root() -> None:
    shows = fixture("ollama_show.json")
    routes = {
        "GET /api/tags": fixture("ollama_tags.json"),
        "GET /api/ps": fixture("ollama_ps.json"),
        "POST /api/show": lambda r: httpx.Response(200, json=shows[json.loads(r.content)["model"]]),
    }
    with use_transport(_router(routes)):
        listing = asyncio.run(local("ollama", "http://127.0.0.1:11434/v1").model_listing())
    assert listing.source and listing.source.startswith("Ollama")
    assert {m.id: m.type for m in listing.models}["synth-embed:latest"] == "embedding"


def test_cloud_readers_send_the_vendor_key_header() -> None:
    seen: list[httpx.Request] = []
    with use_transport(_router({"GET /v1/models": fixture("anthropic_models.json")}, seen)):
        provider = AnthropicProvider(
            name="A", model="m", base_url="https://api.anthropic.com/v1", is_local=False, api_key="sk-ant-test-0000"
        )
        listing = asyncio.run(provider.model_listing())
    assert seen[0].headers["x-api-key"] == "sk-ant-test-0000" and "anthropic-version" in seen[0].headers
    assert seen[0].url.params["limit"] == "1000" and listing.models[0].context_length == 1_000_000
    seen.clear()
    with use_transport(_router({"GET /openai/deployments": fixture("azure_deployments.json")}, seen)):
        azure = AzureProvider(
            name="Az",
            model="chat-prod",
            base_url="https://synthetic.openai.azure.com",
            is_local=False,
            api_key="az-test-key-0000",
            api_version="2024-10-21",
        )
        listing = asyncio.run(azure.model_listing())
    assert seen[0].headers["api-key"] == "az-test-key-0000" and "authorization" not in seen[0].headers
    assert [m.id for m in listing.models] == ["chat-prod", "embed", "chat-new"]
    seen.clear()
    with use_transport(_router({"GET /v1/models": fixture("openai_models.json")}, seen)):
        openai = OpenAIProvider(
            name="O", model="m", base_url="https://api.openai.com/v1", is_local=False, api_key="sk-test-openai-0000"
        )
        chat = asyncio.run(openai.list_models())
    assert seen[0].headers["authorization"] == "Bearer sk-test-openai-0000"
    assert [m.id for m in chat] == ["gpt-synthetic-1", "gpt-synthetic-1-mini"]


def test_reader_errors_name_the_real_reason() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with use_transport(httpx.MockTransport(boom)), pytest.raises(ProviderError) as exc:
        asyncio.run(local("lmstudio", "http://127.0.0.1:1234").model_listing())
    assert exc.value.code == "unreachable"
    with use_transport(_router({"GET /v1/models": lambda r: httpx.Response(401)})), pytest.raises(ProviderError) as exc:
        asyncio.run(
            OpenAIProvider(
                name="O", model="m", base_url="https://api.openai.com/v1", is_local=False, api_key="sk-x-00000000"
            ).model_listing()
        )
    assert exc.value.code == "http_401"


def test_model_list_api_filters_embeddings_and_reports_capabilities(admin_client: TestClient) -> None:
    created = admin_client.post(
        "/api/v1/ai/providers",
        json={"name": "LM", "preset": "lmstudio", "model": "test/vision-chat-8b"},
    ).json()
    assert created["baseUrl"] == "http://127.0.0.1:1234" and created["preset"] == "lmstudio"
    with use_transport(_router({"GET /api/v1/models": fixture("lmstudio_v1_models.json")})):
        listed = admin_client.get(f"/api/v1/ai/providers/{created['id']}/models").json()
        test = admin_client.post(f"/api/v1/ai/providers/{created['id']}/test").json()
        unsaved = admin_client.post(
            "/api/v1/ai/models", json={"preset": "lmstudio", "baseUrl": "http://localhost:1234"}
        )
    ids = [m["id"] for m in listed["models"]]
    assert "text-embedding-synthetic" not in ids and listed["hidden"] == 1
    first = listed["models"][0]
    assert first["loaded"] is True and first["contextLength"] == 32768 and first["vision"] is True
    assert test["ok"] is True and test["modelFound"] is True and test["modelLoaded"] is True
    assert test["source"] == "LM Studio /api/v1/models"
    assert unsaved.status_code == 200 and unsaved.json()["hidden"] == 1
