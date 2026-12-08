"""Test doubles for the AI layer: a fake LLM endpoint behind ``httpx.MockTransport`` (no network, synthetic data)."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import httpx
from fastapi.testclient import TestClient

from app.core.ai.http import use_transport

Reply = dict[str, Any] | httpx.Response | Callable[[httpx.Request], httpx.Response]


def openai_reply(text: str, *, prompt_tokens: int = 11, completion_tokens: int = 7) -> dict[str, Any]:
    return {
        "choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens},
    }


def anthropic_reply(text: str, stop_reason: str = "end_turn") -> dict[str, Any]:
    return {
        "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": text}],
        "stop_reason": stop_reason,
        "usage": {"input_tokens": 12, "output_tokens": 5},
    }


class FakeLLM:
    """Records every request; answers from a queue (``replies``) or ``default``; model lists are built in."""

    def __init__(self, default: Reply | None = None) -> None:
        self.requests: list[httpx.Request] = []
        self.replies: list[Reply] = []
        self.default: Reply = default if default is not None else openai_reply("OK")
        self.models = ["local-model", "vision-model"]

    def queue(self, *replies: Reply) -> FakeLLM:
        self.replies.extend(replies)
        return self

    @property
    def content_requests(self) -> list[httpx.Request]:
        return [r for r in self.requests if r.method == "POST"]

    def bodies(self) -> list[dict[str, Any]]:
        return [json.loads(r.content) for r in self.content_requests]

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if request.method == "GET" and (path.endswith("/api/v1/models") or path.endswith("/api/v0/models")):
            return httpx.Response(404)
        if request.method == "GET" and path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": m} for m in self.models]})
        reply = self.replies.pop(0) if self.replies else self.default
        if callable(reply):
            return reply(request)
        if isinstance(reply, httpx.Response):
            return reply
        return httpx.Response(200, json=reply)

    @contextmanager
    def installed(self) -> Iterator[FakeLLM]:
        with use_transport(httpx.MockTransport(self.handler)):
            yield self


def add_local_provider(client: TestClient, **extra: Any) -> dict[str, Any]:
    body = {
        "name": "LM Studio Test",
        "kind": "openai_compatible",
        "baseUrl": "http://127.0.0.1:1234/v1",
        "model": "local-model",
        "isDefault": True,
        **extra,
    }
    response = client.post("/api/v1/ai/providers", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def add_cloud_provider(client: TestClient, kind: str = "anthropic", **extra: Any) -> dict[str, Any]:
    body = {
        "name": "Claude Test",
        "kind": kind,
        "model": "claude-sonnet-5-5",
        "apiKey": "sk-test-0000000000001234",
        "isDefault": True,
        **extra,
    }
    response = client.post("/api/v1/ai/providers", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def set_local_only(client: TestClient, value: bool) -> None:
    response = client.put("/api/v1/ai/settings", json={"localOnly": value})
    assert response.status_code == 200, response.text
