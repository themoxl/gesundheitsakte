"""HTTP transport for AI endpoints (httpx, async).

* never follows redirects (credentials must not travel to another host)
* local endpoints: no proxies from the environment, every resolved address must be private
* response size limit, short German error hints, upstream bodies are never echoed or logged
* retries for connection errors, 429 and 5xx (``retry-after`` honoured up to 10 s)
* streaming (``stream=True``, OpenAI server-sent events): the timeout is an **inactivity** timeout - a model may
  think for minutes as long as tokens keep coming; the stream is assembled into the non-streaming answer shape.
  A loop guard hangs up when the answer or the reasoning repeats the same block over and over.
* tests inject an ``httpx.MockTransport`` with :func:`use_transport`
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.ai.contract import ProviderError
from app.core.ai.netpolicy import host_of, resolve_is_private

log = logging.getLogger("app.ai")

MAX_RESPONSE_BYTES = 16 * 1024 * 1024
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504, 529})
_transport: httpx.AsyncBaseTransport | None = None

HINTS = {
    400: "Modell, Eingabe und gegebenenfalls Bildunterstützung prüfen.",
    401: "API-Schlüssel prüfen.",
    403: "Zugriffsrechte für diesen Schlüssel prüfen.",
    404: "Modell-ID und Serveradresse prüfen.",
    413: "Eingabe verkleinern (weniger Seiten oder kleinere Bilder).",
    422: "Modell und Bildunterstützung prüfen.",
    429: "Kontingent oder Anfragelimit erreicht.",
}

# loop guard (Provider-Oberflaeche ``loop_guard``): a block of 20-400 characters repeated this often at the end of the
# answer or the reasoning is a loop, checked every LOOP_CHECK_EVERY new characters
LOOP_REPEATS = 6
LOOP_MIN_BLOCK = 20
LOOP_MAX_BLOCK = 400
LOOP_CHECK_EVERY = 1000


def set_test_transport(transport: httpx.AsyncBaseTransport | None) -> None:
    global _transport
    _transport = transport


@contextmanager
def use_transport(transport: httpx.AsyncBaseTransport) -> Iterator[None]:
    """Route every AI request through ``transport`` (tests: ``httpx.MockTransport``)."""
    previous = _transport
    set_test_transport(transport)
    try:
        yield
    finally:
        set_test_transport(previous)


@dataclass
class HttpResult:
    data: Any
    status: int
    bytes_in: int
    duration_ms: int
    streamed: bool = False


async def _check_local(url: str) -> None:
    host = host_of(url)
    if _transport is None and not await asyncio.to_thread(resolve_is_private, host):
        raise ProviderError(
            "local_endpoint_public",
            "Die lokale Adresse zeigt auf ein öffentliches Netz. Bitte die Serveradresse prüfen.",
        )


def _unreachable(local: bool) -> ProviderError:
    message = (
        "Der lokale KI-Server antwortet nicht. LM Studio bzw. den lokalen Server starten und Adresse/Port prüfen."
        if local
        else "Der KI-Anbieter ist nicht erreichbar. Internetverbindung prüfen."
    )
    return ProviderError("unreachable", message, retryable=True)


def find_loop(text: str) -> int | None:
    """Length of a block that repeats :data:`LOOP_REPEATS` times at the end of ``text`` (``None`` = no loop)."""
    size = len(text)
    for block in range(LOOP_MIN_BLOCK, LOOP_MAX_BLOCK + 1):
        span = block * LOOP_REPEATS
        if span > size:
            break
        tail = text[-span:]
        unit = tail[:block]
        if unit.strip() and tail == unit * LOOP_REPEATS:
            return block
    return None


class _StreamAssembler:
    """OpenAI ``chat.completion.chunk`` events -> one ``chat.completion``-shaped dict."""

    def __init__(self) -> None:
        self.content: list[str] = []
        self.reasoning: list[str] = []
        self.content_len = 0
        self.reasoning_len = 0
        self.finish_reason: str | None = None
        self.usage: dict[str, Any] | None = None
        self.model: str | None = None
        self.error = False
        self._checked = {"content": 0, "reasoning": 0}

    def feed(self, event: Any) -> None:
        if not isinstance(event, dict):
            return
        if event.get("error"):
            self.error = True
            return
        if isinstance(event.get("model"), str):
            self.model = event["model"]
        if isinstance(event.get("usage"), dict):
            self.usage = event["usage"]
        choices = event.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            return
        choice = choices[0]
        delta = choice.get("delta") or {}
        if isinstance(delta, dict):
            piece = delta.get("content")
            if isinstance(piece, str) and piece:
                self.content.append(piece)
                self.content_len += len(piece)
            thought = delta.get("reasoning_content") or delta.get("reasoning")
            if isinstance(thought, str) and thought:
                self.reasoning.append(thought)
                self.reasoning_len += len(thought)
        if choice.get("finish_reason"):
            self.finish_reason = str(choice["finish_reason"])

    def check_loop(self) -> None:
        for name, length, parts in (
            ("content", self.content_len, self.content),
            ("reasoning", self.reasoning_len, self.reasoning),
        ):
            if length - self._checked[name] < LOOP_CHECK_EVERY:
                continue
            self._checked[name] = length
            text = "".join(parts)[-(LOOP_MAX_BLOCK * LOOP_REPEATS) :]
            if find_loop(text) is not None:
                where = "im Denken" if name == "reasoning" else "in der Antwort"
                raise ProviderError(
                    "model_loop",
                    f"Das Modell wiederholt sich {where} und wurde angehalten. Erneut versuchen oder den "
                    "Denkmodus unter Einstellungen › KI ändern.",
                    retryable=True,
                )

    def result(self) -> dict[str, Any]:
        message: dict[str, Any] = {"role": "assistant", "content": "".join(self.content)}
        if self.reasoning:
            message["reasoning_content"] = "".join(self.reasoning)
        data: dict[str, Any] = {"choices": [{"message": message, "finish_reason": self.finish_reason}]}
        if self.usage is not None:
            data["usage"] = self.usage
        if self.model:
            data["model"] = self.model
        return data


async def request_json(
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    content: bytes | None = None,
    timeout: float = 120.0,
    local: bool = False,
    retries: int = 2,
    max_bytes: int = MAX_RESPONSE_BYTES,
    stream: bool = False,
) -> HttpResult:
    """Send one request and return parsed JSON. Raises :class:`ProviderError`.

    ``stream=True``: ``timeout`` is the inactivity timeout (seconds without any byte), not a total time; an answer
    with ``text/event-stream`` is assembled from its chunks (other content types are read as plain JSON)."""
    if local:
        await _check_local(url)
    if stream:
        limits = httpx.Timeout(None, connect=min(10.0, timeout), read=timeout, write=max(30.0, timeout))
    else:
        limits = httpx.Timeout(timeout, connect=min(10.0, timeout))
    client = httpx.AsyncClient(follow_redirects=False, trust_env=not local, timeout=limits, transport=_transport)
    started = time.monotonic()
    attempt = 0
    streamed = False
    assembled: dict[str, Any] | None = None
    try:
        while True:
            attempt += 1
            body = bytearray()
            try:
                async with client.stream(method, url, headers=headers, content=content) as response:
                    status = response.status_code
                    if status in RETRY_STATUSES and attempt <= retries:
                        delay = _retry_delay(response, attempt)
                        log.info("AI endpoint answered %s, retry %d in %.1f s", status, attempt, delay)
                        await asyncio.sleep(delay)
                        continue
                    if 300 <= status < 400:
                        raise ProviderError("redirect", "Der KI-Server leitet um. Serveradresse prüfen.", status=status)
                    if status >= 400:
                        hint = HINTS.get(status, "Verfügbarkeit und Einstellungen prüfen.")
                        raise ProviderError(
                            f"http_{status}",
                            f"Der KI-Server meldet HTTP {status}. {hint}",
                            status=status,
                            retryable=status in RETRY_STATUSES,
                        )
                    if stream and "text/event-stream" in response.headers.get("content-type", ""):
                        streamed = True
                        assembled = await _read_events(response, body, max_bytes)
                    else:
                        async for chunk in response.aiter_bytes():
                            body.extend(chunk)
                            if len(body) > max_bytes:
                                raise ProviderError("too_large", "Die Antwort des KI-Servers ist zu groß.")
            except httpx.TimeoutException as exc:
                if stream:
                    raise ProviderError(
                        "idle_timeout",
                        f"Der KI-Server hat {timeout:.0f} s lang nichts mehr gesendet. Modell und Serverstatus "
                        "prüfen oder „Abbruch ohne Lebenszeichen“ erhöhen.",
                        retryable=True,
                    ) from exc
                raise ProviderError(
                    "timeout", "Zeitüberschreitung beim KI-Server. Modell und Serverstatus prüfen.", retryable=True
                ) from exc
            except (httpx.ConnectError, httpx.RemoteProtocolError, httpx.ReadError, httpx.WriteError) as exc:
                if attempt <= retries and not body:
                    await asyncio.sleep(min(4.0, 0.5 * 2**attempt))
                    continue
                raise _unreachable(local) from exc
            except httpx.HTTPError as exc:
                raise _unreachable(local) from exc
            break
        if assembled is not None:
            data: Any = assembled
        else:
            try:
                data = json.loads(bytes(body).decode("utf-8")) if body else None
            except (ValueError, UnicodeDecodeError) as exc:
                raise ProviderError(
                    "invalid_response", "Der KI-Server hat keine gültige JSON-Antwort geliefert."
                ) from exc
        duration = int((time.monotonic() - started) * 1000)
        return HttpResult(data=data, status=status, bytes_in=len(body), duration_ms=duration, streamed=streamed)
    finally:
        await client.aclose()


async def _read_events(response: httpx.Response, body: bytearray, max_bytes: int) -> dict[str, Any]:
    assembler = _StreamAssembler()
    async for line in response.aiter_lines():
        body.extend(line.encode("utf-8"))
        if len(body) > max_bytes:
            raise ProviderError("too_large", "Die Antwort des KI-Servers ist zu groß.")
        line = line.strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload == "[DONE]":
            break
        try:
            event = json.loads(payload)
        except ValueError as exc:
            raise ProviderError("invalid_response", "Der KI-Server hat einen ungültigen Datenstrom geliefert.") from exc
        assembler.feed(event)
        if assembler.error:
            raise ProviderError(
                "stream_error",
                "Der KI-Server hat die Antwort mit einem Fehler abgebrochen. Modell, Eingabe und Bildunterstützung "
                "prüfen.",
            )
        assembler.check_loop()
    return assembler.result()


def _retry_delay(response: httpx.Response, attempt: int) -> float:
    raw = response.headers.get("retry-after", "")
    try:
        return max(0.0, min(10.0, float(raw)))
    except ValueError:
        return min(10.0, 1.0 * 3 ** (attempt - 1))
