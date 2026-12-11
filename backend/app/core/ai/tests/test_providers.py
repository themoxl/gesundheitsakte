"""Provider adapters against a mocked HTTP endpoint (httpx.MockTransport) - request shapes, parsing, errors."""

from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.config import Settings
from app.core.ai.contract import AiImage, AiMessage, AiRequest, PreviewRequiredError, ProviderError
from app.core.ai.http import use_transport
from app.core.ai.jsonutil import (
    STRICT_MAX_OPTIONAL,
    inline_refs,
    parse_json_object,
    strict_complexity,
    strict_schema,
    strict_schema_fits,
)
from app.core.ai.netpolicy import EndpointError, classify, host_is_local, normalize_base_url
from app.core.ai.providers import AnthropicProvider, OpenAICompatibleProvider, OpenAIProvider
from app.core.ai.providers.anthropic import STRUCTURED_MAX_TOKENS
from app.core.ai.tests.fakes import FakeLLM, anthropic_reply, openai_reply
from app.plugins import Registry
from tests.helpers import make_png

SCHEMA = {
    "type": "object",
    "properties": {
        "items": {"type": "array", "items": {"$ref": "#/$defs/Item"}, "minItems": 1},
        "note": {"anyOf": [{"type": "string", "maxLength": 20}, {"type": "null"}]},
    },
    "required": ["items"],
    "$defs": {"Item": {"type": "object", "properties": {"value": {"type": "number", "minimum": 0}}}},
}


def local(*, supports_vision: bool = False, vision_model: str | None = None) -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(
        name="LM",
        model="local-model",
        base_url="http://127.0.0.1:1234/v1",
        is_local=True,
        supports_vision=supports_vision,
        vision_model=vision_model,
    )


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def test_netpolicy_classification() -> None:
    for host in ("localhost", "127.0.0.1", "192.168.1.20", "10.0.0.5", "100.101.1.2", "gpu-box", "lm.local", "[::1]"):
        assert host_is_local(host), host
    for host in ("api.example.org", "8.8.8.8", "lmstudio.example.com"):
        assert not host_is_local(host), host
    assert classify("openai_compatible", "http://192.168.0.9:11434/v1") is True
    assert classify("openai_compatible", "https://llm.example.org/v1") is False
    assert classify("anthropic", None) is False and classify("openai", "http://127.0.0.1") is False
    assert normalize_base_url("http://127.0.0.1:1234/v1/") == "http://127.0.0.1:1234/v1"
    for bad in ("ftp://x", "http://user:pw@host/v1", "http://host/v1?x=1", "nonsense"):
        with pytest.raises(EndpointError):
            normalize_base_url(bad)


def test_json_helpers() -> None:
    assert parse_json_object('```json\n{"a": 1,}\n```') == {"a": 1}
    assert parse_json_object('Hier ist das Ergebnis: {"a": {"b": "x}"}} Danke') == {"a": {"b": "x}"}}
    with pytest.raises(ProviderError):
        parse_json_object("kein json")
    inlined = inline_refs(SCHEMA)
    assert "$defs" not in inlined and inlined["properties"]["items"]["items"]["type"] == "object"
    strict = strict_schema(SCHEMA)
    item = strict["properties"]["items"]["items"]
    assert strict["additionalProperties"] is False and item["additionalProperties"] is False
    assert "minimum" not in item["properties"]["value"] and "minItems" not in strict["properties"]["items"]


def test_openai_compatible_chat_and_think_stripping() -> None:
    fake = FakeLLM(openai_reply("<think>intern</think>Hallo!"))
    with fake.installed():
        result = run(local().run(AiRequest(system="Sei kurz.", messages=[AiMessage(role="user", content="Hi")])))
    assert result.text == "Hallo!" and result.usage.input_tokens == 11
    body = fake.bodies()[0]
    assert body["model"] == "local-model" and body["stream"] is False
    assert body["messages"][0] == {"role": "system", "content": "Sei kurz."}
    assert "response_format" not in body
    assert "authorization" not in {k.lower() for k in fake.content_requests[0].headers}


def test_extract_native_schema_then_fallback_to_prompt() -> None:
    fake = FakeLLM().queue(
        httpx.Response(400, json={"error": "response_format unsupported"}), openai_reply('{"items": []}')
    )
    with fake.installed():
        result = run(local().extract([AiMessage(role="user", content="Dokument")], SCHEMA))
    assert result.data == {"items": []}
    first, second = fake.bodies()
    assert first["response_format"]["type"] == "json_schema" and first["temperature"] == 0
    assert "$defs" not in json.dumps(first["response_format"]["json_schema"]["schema"])
    assert "response_format" not in second
    assert "JSON-Schema" in second["messages"][0]["content"]


def test_extract_invalid_json_gets_one_repair_round() -> None:
    fake = FakeLLM().queue(openai_reply("leider kein JSON"), openai_reply('{"items": [{"value": 1}]}'))
    with fake.installed():
        result = run(local().extract([AiMessage(role="user", content="x")], SCHEMA))
    assert result.data["items"][0]["value"] == 1 and len(fake.content_requests) == 2


def test_invalid_json_keeps_the_prose_answer_for_the_caller() -> None:
    provider = local()
    prepared = provider.prepare(AiRequest(messages=[AiMessage(role="user", content="x")], output_schema=SCHEMA))
    with (
        FakeLLM(openai_reply("<think>intern</think>Leider nur Prosa.")).installed(),
        pytest.raises(ProviderError) as exc,
    ):
        run(provider.send(prepared))
    assert exc.value.code == "invalid_json" and exc.value.raw_text == "Leider nur Prosa."
    assert "Prosa" not in str(exc.value) and "Prosa" not in exc.value.message  # never in the message
    with FakeLLM(httpx.Response(500)).installed(), pytest.raises(ProviderError) as failed:
        run(provider.send(prepared))
    assert failed.value.raw_text is None


def test_vision_request_openai_format() -> None:
    image = AiImage(data_base64=base64.b64encode(make_png()).decode(), label="Seite 1")
    fake = FakeLLM(openai_reply("Ein Bild."))
    provider = local(supports_vision=True, vision_model="vision-model")
    with fake.installed():
        result = run(provider.vision([AiMessage(role="user", content="Was siehst du?")], [image]))
    assert result.model == "vision-model"
    content = fake.bodies()[0]["messages"][-1]["content"]
    assert content[0] == {"type": "text", "text": "Seite 1"}
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")
    with pytest.raises(ProviderError) as exc:
        local().prepare(AiRequest(messages=[AiMessage(role="user", content="x")], images=[image]))
    assert exc.value.code == "no_vision"


def test_anthropic_request_shape_and_parsing() -> None:
    provider = AnthropicProvider(
        name="Claude",
        model="claude-sonnet-5-5",
        base_url="https://api.anthropic.com/v1",
        is_local=False,
        api_key="sk-test-1234",
        supports_vision=True,
    )
    image = AiImage(data_base64=base64.b64encode(make_png()).decode(), label="Seite 2")
    request = AiRequest(
        system="System",
        messages=[AiMessage(role="user", content="Lies das")],
        images=[image],
        output_schema=SCHEMA,
        temperature=0.2,
    )
    prepared = provider.prepare(request)
    body = prepared.body
    assert prepared.url == "https://api.anthropic.com/v1/messages"
    assert "temperature" not in body and body["system"].startswith("System")
    fmt = body["output_config"]["format"]
    assert fmt["type"] == "json_schema" and fmt["schema"]["additionalProperties"] is False
    blocks = body["messages"][0]["content"]
    assert blocks[1]["type"] == "image" and blocks[1]["source"]["media_type"] == "image/png"
    fake = FakeLLM(anthropic_reply('{"items": []}'))
    with fake.installed():
        result = run(provider.send(prepared))
    sent = fake.content_requests[0]
    assert sent.headers["x-api-key"] == "sk-test-1234" and sent.headers["anthropic-version"] == "2026-10-21"
    assert result.data == {"items": []}
    # thinking blocks are ignored, refusals become errors
    fake = FakeLLM(anthropic_reply("", stop_reason="refusal"))
    with fake.installed(), pytest.raises(ProviderError) as exc:
        run(provider.send(provider.prepare(AiRequest(messages=[AiMessage(role="user", content="x")]))))
    assert exc.value.code == "refusal"


def claude(**extra: Any) -> AnthropicProvider:
    options: dict[str, Any] = {
        "name": "Claude",
        "model": "claude-sonnet-5-5",
        "base_url": "https://api.anthropic.com/v1",
        "is_local": False,
        "api_key": "sk-test-1234",
        "supports_vision": True,
        **extra,
    }
    return AnthropicProvider(**options)


def wide_schema(fields: int) -> dict[str, Any]:
    """An object with ``fields`` optional, nullable properties (each one optional + one union)."""
    props = {f"f{i}": {"anyOf": [{"type": "string"}, {"type": "null"}]} for i in range(fields)}
    return {"type": "object", "properties": props}


def test_anthropic_schema_beyond_the_limits_goes_into_the_system_text() -> None:
    assert strict_complexity(SCHEMA) == (2, 1) and strict_schema_fits(SCHEMA)
    assert not strict_schema_fits(wide_schema(STRICT_MAX_OPTIONAL + 1))
    assert not strict_schema_fits(wide_schema(17))  # 17 unions > 16, though only 17 optional
    nullable_list = {"type": "array", "items": {"anyOf": [{"type": "string"}, {"type": "null"}]}}
    assert strict_complexity({"type": "object", "properties": {"a": nullable_list}, "required": ["a"]}) == (0, 1)
    body = claude().prepare(AiRequest(messages=[AiMessage(role="user", content="x")], output_schema=SCHEMA)).body
    assert "output_config" in body
    prepared = claude().prepare(
        AiRequest(messages=[AiMessage(role="user", content="x")], output_schema=wide_schema(30))
    )
    assert "output_config" not in prepared.body and not prepared.native_schema
    assert '"f29"' in prepared.body["system"] and "JSON-Schema" in prepared.body["system"]
    fake = FakeLLM(anthropic_reply('```json\n{"f0": "a"}\n```'))
    with fake.installed():
        assert run(claude().send(prepared)).data == {"f0": "a"}


def test_anthropic_never_sends_a_capture_schema_beyond_the_limits() -> None:
    """Every capture kind: a native schema is within the limits (else HTTP 400), a bigger one is in the prompt."""
    for kind, schema in Registry.discover().capture_schemas.items():
        request = AiRequest(messages=[AiMessage(role="user", content="x")], output_schema=schema.json_schema())
        body = claude().prepare(request).body
        if "output_config" in body:
            assert strict_schema_fits(body["output_config"]["format"]["schema"]), kind
        else:
            assert "JSON-Schema" in body["system"], kind


def test_anthropic_structured_answers_get_room_and_a_cut_answer_is_named() -> None:
    structured = AiRequest(messages=[AiMessage(role="user", content="x")], output_schema=SCHEMA)
    assert claude(max_tokens=4096).prepare(structured).body["max_tokens"] == STRUCTURED_MAX_TOKENS
    assert claude(max_tokens=100000).prepare(structured).body["max_tokens"] == 100000  # a higher setting wins
    explicit = structured.model_copy(update={"max_tokens": 800})
    assert claude().prepare(explicit).body["max_tokens"] == 800  # a caller's own limit stays
    chat = AiRequest(messages=[AiMessage(role="user", content="x")])
    assert claude(max_tokens=4096).prepare(chat).body["max_tokens"] == 4096
    fake = FakeLLM(anthropic_reply('{"items": [{"value": 1', stop_reason="max_tokens"))
    with fake.installed(), pytest.raises(ProviderError) as exc:
        run(claude().send(claude().prepare(structured)))
    assert exc.value.code == "answer_truncated"
    assert claude().truncated({"stop_reason": "model_context_window_exceeded"})
    assert not claude().truncated({"stop_reason": "end_turn"})


def anthropic_sse(*events: dict[str, Any]) -> httpx.Response:
    lines = [f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events]
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, content="".join(lines).encode())


def test_anthropic_streams_and_the_events_are_assembled() -> None:
    fake = FakeLLM(
        anthropic_sse(
            {"type": "message_start", "message": {"model": "claude-sonnet-5-5", "usage": {"input_tokens": 30}}},
            {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": ""}},
            {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": ""}},
            {"type": "content_block_stop", "index": 0},
            {"type": "ping"},
            {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}},
            {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": '{"items": '}},
            {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": "[]}"}},
            {"type": "content_block_stop", "index": 1},
            {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 9}},
            {"type": "message_stop"},
        )
    )
    provider = claude(stream=True)
    request = AiRequest(messages=[AiMessage(role="user", content="x")], output_schema=SCHEMA)
    with fake.installed():
        result = run(provider.send(provider.prepare(request)))
    assert fake.bodies()[0]["stream"] is True
    assert result.data == {"items": []} and result.model == "claude-sonnet-5-5"
    assert result.usage.input_tokens == 30 and result.usage.output_tokens == 9
    cut = anthropic_sse(
        {"type": "message_start", "message": {"usage": {"input_tokens": 30}}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": '{"items": ['}},
        {"type": "message_delta", "delta": {"stop_reason": "max_tokens"}, "usage": {"output_tokens": 64000}},
        {"type": "message_stop"},
    )
    with FakeLLM(cut).installed(), pytest.raises(ProviderError) as exc:
        run(provider.send(provider.prepare(request)))
    assert exc.value.code == "answer_truncated"
    # an overload after HTTP 200 is the streamed 529: retryable, not a rejected request (vision check, preview)
    busy = anthropic_sse(
        {"type": "message_start", "message": {}},
        {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}},
    )
    with FakeLLM(busy).installed(), pytest.raises(ProviderError) as exc:
        run(provider.send(provider.prepare(request)))
    assert exc.value.code == "overloaded" and exc.value.retryable
    failed = anthropic_sse(
        {"type": "message_start", "message": {}},
        {"type": "error", "error": {"type": "invalid_request_error", "message": "bad"}},
    )
    with FakeLLM(failed).installed(), pytest.raises(ProviderError) as exc:
        run(provider.send(provider.prepare(request)))
    assert exc.value.code == "stream_error" and not exc.value.retryable


def test_anthropic_stream_keeps_identical_table_rows() -> None:
    """The loop guard watches Claude's thinking only: six identical empty rows are a valid answer."""
    row = '{"left_db": null, "right_db": null, "masked": null},'
    pieces = ['{"items": ['] + [row] * 40 + ['{"left_db": 1}]}']
    events: list[dict[str, Any]] = [{"type": "message_start", "message": {"usage": {"input_tokens": 3}}}]
    events += [{"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": p}} for p in pieces]
    events += [{"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 400}}]
    provider = claude(stream=True)
    request = AiRequest(messages=[AiMessage(role="user", content="x")], output_schema=SCHEMA)
    with FakeLLM(anthropic_sse(*events)).installed():
        result = run(provider.send(provider.prepare(request)))
    assert len(result.data["items"]) == 41


def test_cloud_providers_refuse_direct_calls_without_preview() -> None:
    provider = OpenAIProvider(
        name="OpenAI", model="gpt-x", base_url="https://api.openai.com/v1", is_local=False, api_key="sk-test-9999"
    )
    with pytest.raises(PreviewRequiredError):
        run(provider.chat([AiMessage(role="user", content="Hallo")]))
    body = provider.prepare(AiRequest(messages=[AiMessage(role="user", content="x")], max_tokens=50)).body
    assert body["store"] is False and body["max_completion_tokens"] == 50 and "max_tokens" not in body


def test_http_errors_never_echo_upstream_bodies() -> None:
    secret_page = "<html>internal stack trace with secrets</html>"
    cases = [
        (httpx.Response(401, text=secret_page), "http_401"),
        (httpx.Response(302, headers={"location": "https://evil.example"}), "redirect"),
        (httpx.Response(200, content=b"not json"), "invalid_response"),
    ]
    for reply, code in cases:
        fake = FakeLLM(reply)
        with fake.installed(), pytest.raises(ProviderError) as exc:
            run(local().chat([AiMessage(role="user", content="x")]))
        assert exc.value.code == code and "secrets" not in exc.value.message


def test_retry_on_503_with_retry_after() -> None:
    fake = FakeLLM().queue(httpx.Response(503, headers={"retry-after": "0"}), openai_reply("zweiter Versuch"))
    with fake.installed():
        result = run(local().chat([AiMessage(role="user", content="x")]))
    assert result.text == "zweiter Versuch" and len(fake.content_requests) == 2


def test_connection_errors_become_unreachable() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with FakeLLM(boom).installed(), pytest.raises(ProviderError) as exc:
        run(local().chat([AiMessage(role="user", content="x")]))
    assert exc.value.code == "unreachable" and "lokale" in exc.value.message


def test_model_listing_lmstudio_inventory_and_fallback() -> None:
    inventory = {
        "models": [
            {
                "type": "llm",
                "key": "qwen-vl",
                "capabilities": {"vision": True},
                "loaded_instances": [{"id": "qwen-vl:1"}],
            },
            {"type": "embedding", "key": "embed"},
        ]
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/models":
            return httpx.Response(200, json=inventory)
        return httpx.Response(200, json={"data": [{"id": "x"}]})

    with use_transport(httpx.MockTransport(handler)):
        fake_handler_models = run(local().list_models())
    assert [m.id for m in fake_handler_models] == ["qwen-vl", "qwen-vl:1"]
    assert fake_handler_models[0].vision is True and fake_handler_models[0].loaded is True
    with FakeLLM().installed():
        models = run(local().list_models())
    assert [m.id for m in models] == ["local-model", "vision-model"]


def test_keystore_encrypts_with_owner_only_key_file(tmp_path: Path) -> None:
    from sqlalchemy.orm import Session

    from app.core.ai.keystore import decrypt_secret, encrypt_secret, key_hint, key_path

    settings = Settings(data_dir=tmp_path / "data", worker_enabled=False, catalog_dir=tmp_path, frontend_dist=tmp_path)
    session = Session(info={"settings": settings})
    token = encrypt_secret(session, "sk-live-abcdef123456")
    assert "sk-live" not in token and decrypt_secret(session, token) == "sk-live-abcdef123456"
    assert decrypt_secret(session, "garbage") is None
    assert key_path(settings).is_file() and key_hint("sk-live-abcdef123456") == "3456"
