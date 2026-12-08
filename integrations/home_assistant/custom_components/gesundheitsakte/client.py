"""Bounded JSON client for the authenticated Gesundheitsakte integration API."""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any
from urllib.parse import quote

import aiohttp

from .const import AI_TIMEOUT, API_ROOT, API_TIMEOUT, MAX_RESPONSE_BYTES
from .protocol import (
    Snapshot,
    Status,
    normalize_url,
    parse_login_link,
    parse_snapshot,
    parse_status,
    validate_token,
)

_SAFE_ERROR_CODES = {
    "invalid_token",
    "token_required",
    "insufficient_scope",
    "person_access_denied",
    "person_changed",
    "not_found",
    "validation_error",
    "invalid_person",
    "ha_ai_cloud_required",
    "ha_ai_unavailable",
    "ha_ai_disabled",
    "ha_ai_invalid_module",
    "ha_ai_busy",
    "ha_ai_error",
    "ha_ai_failed",
    "ha_ai_timeout",
    "ha_token_unbound",
    "ha_person_required",
    "token_person_mismatch",
    "ha_ingest_disabled",
    "home_assistant_person_required",
    "invalid_date_range",
    "invalid_time",
}


class BridgeError(Exception):
    """Safe, stable error: never include HTTP bodies, tokens, or request payloads."""

    def __init__(self, code: str, *, status: int | None = None):
        super().__init__(code)
        self.code = code
        self.status = status

    @property
    def auth_failed(self) -> bool:
        # A revoked token or removed person grant requires a replacement connection.
        return self.status in (401, 403) and self.code not in {
            "ha_ai_disabled",
            "ha_ai_invalid_module",
        }


class BridgeClient:
    """One client for one person-bound credential. Never follows redirects."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        base_url: str,
        token: str,
        *,
        allow_http: bool = False,
    ):
        self._session = session
        self.base_url = normalize_url(base_url, allow_http=allow_http)
        self._token = validate_token(token)

    async def _json(
        self,
        method: str,
        suffix: str,
        *,
        params: list[tuple[str, str]] | None = None,
        payload: dict[str, Any] | None = None,
        timeout: int = API_TIMEOUT,
    ) -> dict[str, Any]:
        # The suffix is always a code-defined API route, never an arbitrary URL supplied by the peer.
        url = f"{self.base_url}{API_ROOT}{suffix}"
        try:
            async with self._session.request(
                method,
                url,
                params=params,
                json=payload,
                headers={
                    "Authorization": f"Bearer {self._token}",
                    "Accept": "application/json",
                },
                timeout=aiohttp.ClientTimeout(total=timeout),
                allow_redirects=False,
                ssl=True,
            ) as response:
                if 300 <= response.status < 400:
                    raise BridgeError("redirect_not_allowed", status=response.status)
                raw = bytearray()
                async for chunk in response.content.iter_chunked(65536):
                    raw.extend(chunk)
                    if len(raw) > MAX_RESPONSE_BYTES:
                        raise BridgeError("response_too_large", status=response.status)
                try:
                    result = json.loads(raw)
                except (ValueError, UnicodeError):
                    if response.status >= 400:
                        raise BridgeError(
                            f"http_{response.status}", status=response.status
                        ) from None
                    raise BridgeError(
                        "invalid_response", status=response.status
                    ) from None
                if response.status >= 400:
                    detail = result.get("detail") if isinstance(result, dict) else None
                    code = detail.get("code") if isinstance(detail, dict) else None
                    raise BridgeError(
                        code
                        if isinstance(code, str) and code in _SAFE_ERROR_CODES
                        else f"http_{response.status}",
                        status=response.status,
                    )
                if not isinstance(result, dict):
                    raise BridgeError("invalid_response", status=response.status)
                return result
        except BridgeError:
            raise
        except TimeoutError:
            raise BridgeError("timeout") from None
        except aiohttp.ClientError:
            raise BridgeError("cannot_connect") from None

    async def login_link(self) -> str:
        """One-time path that logs a browser into the whole app (needs the ``ha.login`` scope)."""
        return parse_login_link(await self._json("POST", "/login-link"))

    async def status(self, expected_person: str | None = None) -> Status:
        return parse_status(await self._json("GET", "/status"), expected_person)

    async def snapshot(
        self, expected_person: str, categories: Iterable[str]
    ) -> Snapshot:
        selected = tuple(categories)
        if not selected:
            # An action-only setup does not fetch any health values at all.
            return Snapshot(await self.status(expected_person), {}, (), None)
        snapshot = parse_snapshot(
            await self._json(
                "GET",
                "/snapshot",
                params=[
                    *(("category", category) for category in selected),
                    ("include_reminders", "false"),
                ],
            ),
            expected_person,
            selected,
        )
        return Snapshot(snapshot.status, snapshot.sensors, (), snapshot.generated_at)

    async def reminders(self, expected_person: str) -> Snapshot:
        # Reminder titles are deliberately excluded from regular polling and only retrieved on demand.
        return parse_snapshot(
            await self._json(
                "GET",
                "/snapshot",
                params=[("category", "reminders"), ("include_reminders", "true")],
            ),
            expected_person,
            ("reminders",),
        )

    async def ask(
        self,
        *,
        kind: str,
        module: str | None = None,
        question: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"kind": kind}
        for key, value in (
            ("module", module),
            ("question", question),
            ("from", from_date),
            ("to", to_date),
        ):
            if value is not None:
                payload[key] = value
        return await self._json("POST", "/ai", payload=payload, timeout=AI_TIMEOUT)

    async def send_measurements(self, states: list[dict[str, Any]]) -> dict[str, Any]:
        return await self._json("POST", "/ingest", payload={"states": states})

    async def complete_reminder(self, reminder_id: str) -> dict[str, Any]:
        # IDs are path segments, not URLs.
        return await self._json(
            "POST", f"/reminders/{quote(reminder_id, safe='')}/complete"
        )

    async def log_event(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._json("POST", "/journal", payload=payload)
