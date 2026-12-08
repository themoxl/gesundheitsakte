"""Security middleware (pure ASGI), ported from DICOM-Viewer's ``dispatch`` checks:

* **Host check** against DNS rebinding: only loopback names, ``GA_HOST`` and ``GA_ALLOWED_HOSTS``.
* **Origin check** for unsafe methods (POST/PUT/PATCH/DELETE): a present ``Origin`` must match the
  ``Host`` (same origin) or ``GA_ALLOWED_ORIGINS``. Without ``Origin``, unsafe requests are only allowed if
  they carry no session cookie (API-token clients like Home Assistant; CSRF needs cookies).
  ``Sec-Fetch-Site: cross-site`` is always rejected for unsafe methods.
* **Body size limit** (``GA_MAX_BODY_MB``), also for chunked uploads.
* **Security headers** incl. a strict CSP on every response; ``Cache-Control: no-store`` for ``/api``.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, MutableMapping, Sequence
from typing import Any
from urllib.parse import urlsplit

from app.config import Settings
from app.core.auth.service import SESSION_COOKIES

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def build_csp(frame_ancestors: Sequence[str] = ()) -> str:
    ancestors = " ".join(frame_ancestors) if frame_ancestors else "'none'"
    return "; ".join(
        [
            "default-src 'self'",
            "script-src 'self' 'wasm-unsafe-eval'",
            "style-src 'self' 'unsafe-inline'",
            "img-src 'self' blob: data:",
            "font-src 'self' data:",
            "connect-src 'self'",
            "worker-src 'self' blob:",
            "manifest-src 'self'",
            "media-src 'self' blob:",
            "object-src 'none'",
            f"frame-ancestors {ancestors}",
            "base-uri 'none'",
            "form-action 'self'",
        ]
    )


def build_security_headers(frame_ancestors: Sequence[str] = ()) -> list[tuple[bytes, bytes]]:
    """Headers for every response. ``frame_ancestors`` (``GA_FRAME_ANCESTORS``) lets exactly these
    origins embed the app, e.g. a Home Assistant sidebar panel; without it nobody may (DENY)."""
    headers = [
        (b"content-security-policy", build_csp(frame_ancestors).encode()),
        (b"x-content-type-options", b"nosniff"),
        (b"referrer-policy", b"no-referrer"),
        (b"cross-origin-opener-policy", b"same-origin"),
        (b"cross-origin-resource-policy", b"same-origin"),
        (b"permissions-policy", b"camera=(self), microphone=(), geolocation=(), payment=(), usb=()"),
    ]
    if not frame_ancestors:
        # X-Frame-Options cannot name origins; with an allow-list the CSP alone decides.
        headers.insert(2, (b"x-frame-options", b"DENY"))
    return headers


CSP = build_csp()
SECURITY_HEADERS: list[tuple[bytes, bytes]] = build_security_headers()


class BodyTooLarge(Exception):
    pass


def split_host(host_header: str) -> str:
    """``"[::1]:8000"`` -> ``"::1"``, ``"example.org:443"`` -> ``"example.org"`` (lowercase)."""
    host = host_header.strip().lower()
    if host.startswith("["):
        return host[1 : host.find("]")] if "]" in host else host
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


class SecurityMiddleware:
    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.max_body = settings.max_body_bytes
        hosts = set(LOOPBACK_HOSTS)
        if settings.host not in ("0.0.0.0", "::", ""):  # noqa: S104 - comparison, not binding
            hosts.add(settings.host.lower())
        self.exact_hosts = hosts | {h.lower() for h in settings.allowed_hosts if not h.startswith(".") and h != "*"}
        self.suffix_hosts = tuple(h.lower() for h in settings.allowed_hosts if h.startswith("."))
        self.any_host = "*" in settings.allowed_hosts
        self.allowed_origins = {o.rstrip("/").lower() for o in settings.allowed_origins}
        self.security_headers = build_security_headers(settings.frame_ancestors)

    def host_allowed(self, host_header: str) -> bool:
        if self.any_host:
            return True
        host = split_host(host_header)
        return host in self.exact_hosts or (bool(self.suffix_hosts) and host.endswith(self.suffix_hosts))

    def origin_allowed(self, origin: str, host_header: str) -> bool:
        origin = origin.rstrip("/").lower()
        if origin in self.allowed_origins:
            return True
        parts = urlsplit(origin)
        return parts.scheme in ("http", "https") and parts.netloc == host_header.strip().lower()

    async def _reject(self, send: Send, status: int, code: str, message: str) -> None:
        body = json.dumps({"detail": {"code": code, "message": message}}).encode()
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
            (b"cache-control", b"no-store"),
            *self.security_headers,
        ]
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        host = headers.get("host", "")
        if not self.host_allowed(host):
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
                return
            await self._reject(send, 403, "host_not_allowed", "Host not allowed (see GA_ALLOWED_HOSTS)")
            return
        if scope["type"] == "websocket":
            origin = headers.get("origin")
            if origin is not None and not self.origin_allowed(origin, host):
                await send({"type": "websocket.close", "code": 1008})
                return
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "GET").upper()
        if method not in SAFE_METHODS:
            origin = headers.get("origin")
            if headers.get("sec-fetch-site") == "cross-site":
                await self._reject(send, 403, "cross_site_request", "Cross-site request blocked")
                return
            if origin is not None:
                if not self.origin_allowed(origin, host):
                    await self._reject(send, 403, "origin_mismatch", "Origin not allowed")
                    return
            elif any(f"{name}=" in headers.get("cookie", "") for name in SESSION_COOKIES):
                await self._reject(send, 403, "origin_required", "Origin header required")
                return

        length = headers.get("content-length")
        if length is not None and length.isdigit() and int(length) > self.max_body:
            await self._reject(send, 413, "payload_too_large", "Request body too large")
            return

        is_api = scope.get("path", "").startswith("/api/")
        received = 0
        started = False

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_body:
                    raise BodyTooLarge
            return message

        async def secure_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                existing = {k.lower() for k, _ in message.get("headers", [])}
                extra = [(k, v) for k, v in self.security_headers if k not in existing]
                if is_api and b"cache-control" not in existing:
                    extra.append((b"cache-control", b"no-store"))
                message["headers"] = [*message.get("headers", []), *extra]
            await send(message)

        try:
            await self.app(scope, limited_receive, secure_send)
        except BodyTooLarge:
            if not started:
                await self._reject(send, 413, "payload_too_large", "Request body too large")
