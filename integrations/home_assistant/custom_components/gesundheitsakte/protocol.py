"""Validate the bridge protocol without depending on Home Assistant.

The URL is supplied explicitly by the user; never use a returned URL to make an API request.
The parser drops categories that were not selected, and fails closed if the token's person changes.
"""

from __future__ import annotations

import hashlib
import ipaddress
import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from .const import CATEGORY_SCOPES

_SENSOR_ID = re.compile(r"^[a-zA-Z0-9_.:-]{1,128}$")
_SAFE_TOKEN = re.compile(r"^ga_[A-Za-z0-9_.~-]{16,512}$")
_AI_MODES = {"disabled", "local", "cloud_required", "off", "blocked"}


class ProtocolError(ValueError):
    """The peer did not return valid bridge data."""


def normalize_url(value: str, *, allow_http: bool = False) -> str:
    """Validate and normalize an instance origin, rejecting user info, queries, paths and fragments."""
    if not isinstance(value, str):
        raise ProtocolError("invalid_url")
    value = value.strip()
    if (
        not value
        or len(value) > 2048
        or any(ch.isspace() or ord(ch) < 32 for ch in value)
        or "\\" in value
    ):
        raise ProtocolError("invalid_url")
    try:
        parsed = urlsplit(value)
        port = parsed.port
        host = parsed.hostname
        if (
            parsed.scheme.lower() not in ("http", "https")
            or not parsed.netloc
            or not host
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path not in ("", "/")
            or "?" in value
            or "#" in value
            or not 1 <= (port or 1) <= 65535
            or port == 0
        ):
            raise ValueError
        scheme = parsed.scheme.lower()
        if ":" in host:
            # Scoped addresses are deliberately unsupported; use a stable DNS name or LAN address.
            if "%" in host:
                raise ValueError
            address = f"[{ipaddress.IPv6Address(host).compressed}]"
        else:
            address = host.encode("idna").decode("ascii").lower()
            labels = address.rstrip(".").split(".")
            if len(address) > 253 or not all(
                re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                for label in labels
            ):
                raise ValueError
            address = address.rstrip(".")
    except (ValueError, UnicodeError):
        raise ProtocolError("invalid_url") from None
    if scheme == "http" and not allow_http:
        raise ProtocolError("http_not_confirmed")
    port_suffix = (
        f":{port}"
        if port is not None and port != (443 if scheme == "https" else 80)
        else ""
    )
    return f"{scheme}://{address}{port_suffix}"


def parse_panel_urls(
    raw: Any, primary: str | None = None, *, limit: int = 5
) -> list[str]:
    """Further browser addresses of the sidebar panel, normalized and without the main one.

    Form input is one address per line (commas and spaces also separate); stored options are a list.
    Each must be a plain origin like the main address; at most ``limit``.
    """
    if raw is None:
        return []
    if isinstance(raw, str):
        parts: list[Any] = re.split(r"[\s,]+", raw)
    elif isinstance(raw, list):
        parts = raw
    else:
        raise ProtocolError("invalid_panel_urls")
    urls: list[str] = []
    for part in parts:
        if part == "":
            continue
        try:
            url = normalize_url(part, allow_http=True)
        except ProtocolError:
            raise ProtocolError("invalid_panel_urls") from None
        if url != primary and url not in urls:
            urls.append(url)
    if len(urls) > limit:
        raise ProtocolError("invalid_panel_urls")
    return urls


LOGIN_PATH_PREFIX = "/api/v1/auth/ticket?ticket="
_TICKET = re.compile(r"[A-Za-z0-9_-]{16,128}")


def parse_login_link(raw: Any) -> str:
    """The relative one-time login path of ``POST /login-link`` - never an absolute URL or another route."""
    path = raw.get("path") if isinstance(raw, dict) else None
    if (
        not isinstance(path, str)
        or not path.startswith(LOGIN_PATH_PREFIX)
        or not _TICKET.fullmatch(path[len(LOGIN_PATH_PREFIX) :])
    ):
        raise ProtocolError("invalid_response")
    return path


def validate_token(value: str) -> str:
    if not isinstance(value, str) or not _SAFE_TOKEN.fullmatch(value.strip()):
        raise ProtocolError("invalid_auth")
    return value.strip()


def instance_id(base_url: str, person_id: str) -> str:
    """A stable, non-secret identifier for one instance/person pair."""
    return hashlib.sha256(f"{base_url}\0{person_id}".encode()).hexdigest()


def safe_path(value: Any) -> str | None:
    if (
        isinstance(value, str)
        and value.startswith("/")
        and not value.startswith("//")
        and not "\\" in value
        and len(value) <= 2048
        and not any(ord(ch) < 32 or ord(ch) == 127 for ch in value)
    ):
        return value
    return None


def safe_link(base_url: str, path: Any) -> str | None:
    route = safe_path(path)
    return base_url + route if route else None


def allowed_categories(capabilities: Iterable[str]) -> tuple[str, ...]:
    available = set(capabilities)
    return tuple(
        category for category, scope in CATEGORY_SCOPES.items() if scope in available
    )


def _short_text(value: Any, *, limit: int = 255) -> str:
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > limit
        or any(ord(ch) < 32 for ch in value)
    ):
        raise ProtocolError("invalid_response")
    return value


def _optional_date(value: Any) -> str | None:
    if value is None:
        return None
    text = _short_text(value, limit=64)
    try:
        timestamp = datetime.fromisoformat(text)
        if timestamp.tzinfo is None:
            raise ValueError
    except ValueError:
        raise ProtocolError("invalid_response") from None
    return timestamp.isoformat()


@dataclass(frozen=True)
class Status:
    person_id: str
    person_label: str
    data_version: int
    capabilities: frozenset[str]
    ai_mode: str


@dataclass(frozen=True)
class SensorValue:
    id: str
    label: str
    category: str
    value: int | float | str | bool | None
    unit: str | None
    at: str | None
    path: str | None


@dataclass(frozen=True)
class ReminderValue:
    id: str
    title: str
    due_at: str
    source_module: str
    path: str | None

    def as_dict(self, base_url: str) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "dueAt": self.due_at,
            "sourceModule": self.source_module,
            "path": self.path,
            "url": safe_link(base_url, self.path),
        }


@dataclass(frozen=True)
class Snapshot:
    status: Status
    sensors: dict[str, SensorValue]
    reminders: tuple[ReminderValue, ...]
    generated_at: str | None


def parse_status(raw: Any, expected_person: str | None = None) -> Status:
    if (
        not isinstance(raw, dict)
        or type(raw.get("apiVersion")) is not int
        or raw["apiVersion"] != 1
    ):
        raise ProtocolError("incompatible_version")
    person_id = _short_text(raw.get("personId"), limit=128)
    if expected_person is not None and person_id != expected_person:
        raise ProtocolError("person_changed")
    label = _short_text(raw.get("personLabel"), limit=255)
    version, capabilities, mode = (
        raw.get("dataVersion"),
        raw.get("capabilities"),
        raw.get("aiMode"),
    )
    if (
        type(version) is not int
        or version < 0
        or not isinstance(capabilities, list)
        or not all(
            isinstance(scope, str) and len(scope) <= 64 for scope in capabilities
        )
        or "ha.read" not in capabilities
        or not isinstance(mode, str)
        or mode not in _AI_MODES
    ):
        raise ProtocolError("invalid_response")
    return Status(person_id, label, version, frozenset(capabilities), mode)


def parse_snapshot(
    raw: Any, expected_person: str, categories: Iterable[str]
) -> Snapshot:
    status = parse_status(raw, expected_person)
    allowed = set(categories) & set(allowed_categories(status.capabilities))
    if not isinstance(raw.get("sensors"), list) or not isinstance(
        raw.get("reminders"), list
    ):
        raise ProtocolError("invalid_response")
    sensors: dict[str, SensorValue] = {}
    for row in raw["sensors"]:
        if not isinstance(row, dict):
            raise ProtocolError("invalid_response")
        category = row.get("category")
        if not isinstance(category, str) or category not in allowed:
            continue
        sensor_id = _short_text(row.get("id"), limit=128)
        if not _SENSOR_ID.fullmatch(sensor_id) or sensor_id in sensors:
            raise ProtocolError("invalid_response")
        value = row.get("value")
        if value is not None and type(value) not in (int, float, str, bool):
            raise ProtocolError("invalid_response")
        if isinstance(value, float) and not math.isfinite(value):
            raise ProtocolError("invalid_response")
        if isinstance(value, str):
            # HA's state storage is limited; never put long report/document text into a sensor.
            value = value[:255]
        raw_unit = row.get("unit")
        unit = _short_text(raw_unit, limit=64) if raw_unit else None
        sensors[sensor_id] = SensorValue(
            sensor_id,
            _short_text(row.get("label")),
            category,
            value,
            unit,
            _optional_date(row.get("at")),
            safe_path(row.get("path")),
        )
    reminders: list[ReminderValue] = []
    if "reminders" in allowed:
        for row in raw["reminders"]:
            if not isinstance(row, dict):
                raise ProtocolError("invalid_response")
            due_at = _optional_date(row.get("dueAt"))
            if due_at is None:
                raise ProtocolError("invalid_response")
            reminders.append(
                ReminderValue(
                    _short_text(row.get("id"), limit=128),
                    _short_text(row.get("title"), limit=300),
                    due_at,
                    _short_text(row.get("sourceModule"), limit=64),
                    safe_path(row.get("path")),
                )
            )
    return Snapshot(
        status, sensors, tuple(reminders), _optional_date(raw.get("generatedAt"))
    )
