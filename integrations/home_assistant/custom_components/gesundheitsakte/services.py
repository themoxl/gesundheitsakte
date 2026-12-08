"""Explicit actions. No polling action writes or calls the AI provider.

Admin users may invoke actions manually; user-less contexts are configured local
automations. Keep prompts, replies, journal descriptions and reminder lists out of logs/state.
Every request remains limited by its person-bound token and current server permissions.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_CONFIG_ENTRY_ID
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .client import BridgeError
from .const import DOMAIN, JOURNAL_KINDS, QUESTION_MODULES
from .coordinator import GesundheitsakteCoordinator
from .protocol import ProtocolError, safe_link, safe_path

_TARGET = {vol.Required(ATTR_CONFIG_ENTRY_ID): cv.string}
_TIME_RANGE = {vol.Optional("from"): cv.date, vol.Optional("to"): cv.date}
_OPTIONAL_QUESTION = vol.All(cv.string, vol.Length(min=1, max=4000))
_DATA_SCOPES = {
    "labs": {"ha.labs"},
    "vitals": {"ha.vitals"},
    "journal": {"ha.journal"},
    "reminders": {"ha.reminders"},
    "episodes": {"ha.records", "ha.vitals"},
    "trends": {"ha.records", "ha.vitals"},
    "timeline": {"ha.records", "ha.vitals", "ha.labs", "ha.journal", "ha.reminders"},
}
_TIME_ATTRIBUTES = (
    "measured_at",
    "measurement_time",
    "timestamp",
    "last_measurement",
    "last_measured",
    "time",
)
_UNAVAILABLE_STATES = {"", "unknown", "unavailable", "none", "null"}


async def _target(
    hass: HomeAssistant, call: ServiceCall, *scopes: str
) -> tuple[GesundheitsakteCoordinator, Any]:
    if call.context.user_id is not None:
        user = await hass.auth.async_get_user(call.context.user_id)
        if user is None or not user.is_admin:
            raise ServiceValidationError(
                "Gesundheitsakte actions require a Home Assistant administrator"
            )
    entry = hass.config_entries.async_get_entry(call.data[ATTR_CONFIG_ENTRY_ID])
    if (
        entry is None
        or entry.domain != DOMAIN
        or entry.state is not ConfigEntryState.LOADED
    ):
        raise ServiceValidationError(
            "Select a loaded Gesundheitsakte configuration entry"
        )
    coordinator = entry.runtime_data
    if not isinstance(coordinator, GesundheitsakteCoordinator):
        raise ServiceValidationError("Gesundheitsakte connection is not ready")
    # Check live token/person identity rather than relying solely on cached capabilities.
    try:
        status = await coordinator.client.status(coordinator.person_id)
    except (BridgeError, ProtocolError) as err:
        raise _safe_error(err, coordinator) from None
    if not {"ha.read", *scopes}.issubset(status.capabilities):
        raise ServiceValidationError(
            "The Gesundheitsakte token has not been granted the scopes required for this action"
        )
    return coordinator, status


def _safe_error(
    err: BridgeError | ProtocolError, coordinator: GesundheitsakteCoordinator
) -> HomeAssistantError:
    # Only known, non-sensitive failure classes. Do not copy upstream body/header/payload into HA logs.
    if isinstance(err, BridgeError):
        if err.code == "ha_ai_cloud_required":
            return HomeAssistantError(
                f"Cloud AI needs explicit approval in Gesundheitsakte: {coordinator.client.base_url}/labs?tab=report"
            )
        if err.code in {"ha_ai_unavailable", "ha_ai_disabled"}:
            return HomeAssistantError(
                "Local AI is unavailable or disabled in Gesundheitsakte"
            )
        if err.code == "ha_ai_busy" or err.status == 429:
            return HomeAssistantError("Gesundheitsakte AI is busy; try again later")
        if err.auth_failed:
            return ServiceValidationError(
                "The token is invalid or does not allow this action; check the connection and permissions"
            )
        if err.status in {400, 404, 422}:
            return ServiceValidationError(
                "Gesundheitsakte rejected this action or the selected entry no longer exists"
            )
        if err.code == "timeout":
            return HomeAssistantError("Gesundheitsakte did not respond in time")
    return HomeAssistantError(
        "Gesundheitsakte request failed; check the integration connection"
    )


def _date_range(data: dict[str, Any]) -> tuple[str | None, str | None]:
    from_date, to_date = data.get("from"), data.get("to")
    if from_date and to_date and from_date > to_date:
        raise ServiceValidationError("Start date must not be after end date")
    return (
        from_date.isoformat() if from_date else None,
        to_date.isoformat() if to_date else None,
    )


def _ai_response(
    result: dict[str, Any], coordinator: GesundheitsakteCoordinator
) -> dict[str, Any]:
    if result.get("status") not in {"done", "refused"} or not isinstance(
        result.get("text"), str
    ):
        raise HomeAssistantError("Unexpected AI response from Gesundheitsakte")
    return {
        "status": result["status"],
        "text": result["text"],
        "model": result.get("model"),
        "sources": result.get("sources", []),
        "warnings": result.get("warnings", []),
        "path": safe_path(result.get("path")),
        "url": safe_link(coordinator.client.base_url, result.get("path")),
    }


async def _ask(hass: HomeAssistant, call: ServiceCall, kind: str) -> dict[str, Any]:
    module = "labs" if kind == "lab_report" else call.data.get("module", "vitals")
    coordinator, status = await _target(
        hass, call, "ha.ai", *_DATA_SCOPES.get(module, {"ha.records"})
    )
    if status.ai_mode == "cloud_required":
        raise HomeAssistantError(
            f"Cloud AI needs explicit approval in Gesundheitsakte: {coordinator.client.base_url}/labs?tab=report"
        )
    if status.ai_mode != "local":
        raise HomeAssistantError(
            "Enable a local AI model in Gesundheitsakte before using this action"
        )
    from_date, to_date = _date_range(call.data)
    question = call.data.get("question")
    if kind == "question" and not (question and question.strip()):
        raise ServiceValidationError("Question must not be empty")
    try:
        result = await coordinator.client.ask(
            kind=kind,
            module=module,
            question=question,
            from_date=from_date,
            to_date=to_date,
        )
    except (BridgeError, ProtocolError) as err:
        raise _safe_error(err, coordinator) from None
    return _ai_response(result, coordinator)


def _state_payload(
    hass: HomeAssistant, entity_id: str, code: str | None, group_key: str | None
) -> dict[str, Any]:
    if not entity_id.startswith("sensor."):
        raise ServiceValidationError(
            "Only physical sensor entities can be used as measurements"
        )
    # Reject bridge-created entities entirely, avoiding feedback loops when automations mirror sensors.
    entity = er.async_get(hass).async_get(entity_id)
    if (entity and entity.platform == DOMAIN) or entity_id.startswith(
        "sensor.gesundheitsakte_"
    ):
        raise ServiceValidationError(
            "Do not send Gesundheitsakte's own sensor entities back to the health record"
        )
    state = hass.states.get(entity_id)
    if state is None or state.state.strip().lower() in _UNAVAILABLE_STATES:
        raise ServiceValidationError("Selected source sensor is missing or unavailable")
    # Whitelist only timestamps and unit/name; avoid exporting the sensor's unrelated raw attributes.
    attributes: dict[str, Any] = {}
    for key in (*_TIME_ATTRIBUTES, "unit_of_measurement", "friendly_name"):
        value = state.attributes.get(key)
        if isinstance(value, datetime):
            attributes[key] = value.isoformat()
        elif isinstance(value, str) and len(value) <= 255:
            attributes[key] = value
    payload: dict[str, Any] = {
        "entity_id": entity_id,
        "state": state.state[:255],
        "attributes": attributes,
        "last_changed": state.last_changed.isoformat(),
        "last_updated": state.last_updated.isoformat(),
    }
    if isinstance(attributes.get("unit_of_measurement"), str):
        payload["unit"] = attributes["unit_of_measurement"]
    if code:
        payload["code"] = code
    if group_key:
        payload["group_key"] = group_key
    return payload


def _timestamp(value: str) -> datetime:
    parsed = dt_util.parse_datetime(value)
    if parsed is None:
        raise ServiceValidationError("Invalid journal timestamp")
    if parsed.tzinfo is None:
        # HA datetime selectors are local; convert to unambiguous UTC before transmission.
        parsed = parsed.replace(tzinfo=dt_util.DEFAULT_TIME_ZONE)
    return dt_util.as_utc(parsed)


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register once at domain level; every invocation selects an explicit config entry."""
    if hass.services.has_service(DOMAIN, "ask"):
        return

    async def ask(call: ServiceCall):
        return await _ask(hass, call, "question")

    async def create_lab_report(call: ServiceCall):
        return await _ask(hass, call, "lab_report")

    async def send_measurement(call: ServiceCall):
        coordinator, _ = await _target(hass, call, "ha.ingest")
        entity_ids = call.data["entity_id"]
        code = call.data.get("code")
        if code and len(entity_ids) != 1:
            raise ServiceValidationError(
                "An explicit observation code can only be used with one entity; map multiple sensors in Gesundheitsakte"
            )
        payload = [
            _state_payload(hass, entity_id, code, call.data.get("group_key"))
            for entity_id in entity_ids
        ]
        try:
            result = await coordinator.client.send_measurements(payload)
        except (BridgeError, ProtocolError) as err:
            raise _safe_error(err, coordinator) from None
        await coordinator.async_request_refresh()
        if result.get("rejected", 0):
            raise HomeAssistantError(
                "At least one sensor value was rejected; check the sensor mapping, measurement time and unit in Gesundheitsakte"
            )
        return result if call.return_response else None

    async def list_reminders(call: ServiceCall):
        coordinator, _ = await _target(hass, call, "ha.reminders")
        try:
            snapshot = await coordinator.client.reminders(coordinator.person_id)
        except (BridgeError, ProtocolError) as err:
            raise _safe_error(err, coordinator) from None
        return {
            "reminders": [
                row.as_dict(coordinator.client.base_url) for row in snapshot.reminders
            ]
        }

    async def complete_reminder(call: ServiceCall):
        coordinator, _ = await _target(hass, call, "ha.reminders", "ha.reminders.write")
        try:
            result = await coordinator.client.complete_reminder(
                call.data["reminder_id"]
            )
        except (BridgeError, ProtocolError) as err:
            raise _safe_error(err, coordinator) from None
        await coordinator.async_request_refresh()
        return result if call.return_response else None

    async def log_event(call: ServiceCall):
        coordinator, _ = await _target(hass, call, "ha.journal.write")
        data = call.data
        start = _timestamp(data["start_at"])
        end = _timestamp(data["end_at"]) if data.get("end_at") else None
        if end is not None and end <= start:
            raise ServiceValidationError("End time must be after start time")
        payload: dict[str, Any] = {
            "kind": data["kind"],
            "title": data["title"],
            "startAt": start.isoformat(),
        }
        if end is not None:
            payload["endAt"] = end.isoformat()
        for field, remote in (
            ("description", "description"),
            ("tags", "tags"),
            ("source_ref", "sourceRef"),
        ):
            if field in data:
                payload[remote] = data[field]
        try:
            result = await coordinator.client.log_event(payload)
        except (BridgeError, ProtocolError) as err:
            raise _safe_error(err, coordinator) from None
        await coordinator.async_request_refresh()
        return result if call.return_response else None

    hass.services.async_register(
        DOMAIN,
        "ask",
        ask,
        schema=vol.Schema(
            {
                **_TARGET,
                **_TIME_RANGE,
                vol.Required("question"): _OPTIONAL_QUESTION,
                vol.Optional("module", default="vitals"): vol.In(QUESTION_MODULES),
            }
        ),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        "create_lab_report",
        create_lab_report,
        schema=vol.Schema(
            {
                **_TARGET,
                **_TIME_RANGE,
                vol.Optional("question"): _OPTIONAL_QUESTION,
            }
        ),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        "send_measurement",
        send_measurement,
        schema=vol.Schema(
            {
                **_TARGET,
                vol.Required("entity_id"): vol.All(
                    cv.entity_ids, vol.Length(min=1, max=32)
                ),
                vol.Optional("code"): vol.Match(r"^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,63}$"),
                vol.Optional("group_key"): vol.All(
                    cv.string, vol.Length(min=1, max=120)
                ),
            }
        ),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        "list_reminders",
        list_reminders,
        schema=vol.Schema(_TARGET),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        "complete_reminder",
        complete_reminder,
        schema=vol.Schema(
            {
                **_TARGET,
                vol.Required("reminder_id"): vol.Match(r"^[a-zA-Z0-9_-]{1,128}$"),
            }
        ),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        "log_event",
        log_event,
        schema=vol.Schema(
            {
                **_TARGET,
                vol.Required("kind"): vol.In(JOURNAL_KINDS),
                vol.Required("title"): vol.All(cv.string, vol.Length(min=1, max=200)),
                vol.Required("start_at"): cv.string,
                vol.Optional("end_at"): cv.string,
                vol.Optional("description"): vol.All(cv.string, vol.Length(max=20000)),
                vol.Optional("tags"): vol.All(cv.ensure_list, [cv.string]),
                vol.Optional("source_ref"): vol.All(
                    cv.string, vol.Length(min=1, max=256)
                ),
            }
        ),
        supports_response=SupportsResponse.OPTIONAL,
    )
