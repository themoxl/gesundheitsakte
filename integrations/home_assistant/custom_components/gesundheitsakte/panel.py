"""Sidebar panel: the whole Gesundheitsakte in Home Assistant, logged in through one-time links.

Opt-in per connection (options flow) and only for tokens with the explicit ``ha.login`` scope. The
token never reaches the browser: the panel asks Home Assistant (admins only) for a link, Home
Assistant asks the server, and the browser gets a single-use path that works for 60 seconds.

Besides the main browser address, further ones may be configured (e.g. plain HTTP at home next to
HTTPS via Tailscale). The browser picks the one on the same host as the page Home Assistant is open
under and names it in the request; Home Assistant only builds login links for configured addresses.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant, callback

from .client import BridgeError
from .const import (
    CONF_PANEL,
    CONF_PANEL_URL,
    CONF_PANEL_URLS,
    DOMAIN,
    PANEL_ELEMENT,
    PANEL_PATH,
    PANEL_STATIC,
)
from .protocol import ProtocolError

_LOGGER = logging.getLogger(__name__)
_HERE = Path(__file__).parent
_OWNER = f"{DOMAIN}_panel_owner"


def _version() -> str:
    try:
        return str(json.loads((_HERE / "manifest.json").read_text("utf-8"))["version"])
    except (OSError, ValueError, KeyError):
        return "0"


async def async_setup_panel_support(hass: HomeAssistant) -> None:
    """Once per Home Assistant start: the panel script and the link command."""
    await hass.http.async_register_static_paths(
        [StaticPathConfig(PANEL_STATIC, str(_HERE / "frontend"), False)]
    )
    websocket_api.async_register_command(hass, ws_login_url)


def _panel_urls(entry: ConfigEntry) -> list[str]:
    """Main browser address first, then the further ones (already normalized)."""
    primary = entry.options[CONF_PANEL_URL]
    extra = entry.options.get(CONF_PANEL_URLS) or []
    return [primary, *(url for url in extra if url != primary)]


async def async_register_entry_panel(hass: HomeAssistant, entry: ConfigEntry) -> None:
    if not entry.options.get(CONF_PANEL) or not entry.options.get(CONF_PANEL_URL):
        return
    if hass.data.get(_OWNER) not in (None, entry.entry_id):
        _LOGGER.warning(
            "Another Gesundheitsakte connection already shows the sidebar panel"
        )
        return
    version = await hass.async_add_executor_job(_version)
    try:
        await panel_custom.async_register_panel(
            hass,
            frontend_url_path=PANEL_PATH,
            webcomponent_name=PANEL_ELEMENT,
            sidebar_title="Gesundheitsakte",
            sidebar_icon="mdi:heart-pulse",
            module_url=f"{PANEL_STATIC}/{PANEL_ELEMENT}.js?v={version}",
            embed_iframe=False,
            require_admin=True,
            config={
                "entry_id": entry.entry_id,
                "url": entry.options[CONF_PANEL_URL],
                "urls": _panel_urls(entry),
            },
        )
    except ValueError:
        # e.g. a dashboard that already uses /gesundheitsakte
        _LOGGER.warning(
            "The sidebar path /%s is already taken; panel not shown", PANEL_PATH
        )
        return
    hass.data[_OWNER] = entry.entry_id


@callback
def async_remove_entry_panel(hass: HomeAssistant, entry: ConfigEntry) -> None:
    if hass.data.get(_OWNER) == entry.entry_id:
        frontend.async_remove_panel(hass, PANEL_PATH)
        hass.data.pop(_OWNER)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/login_url",
        vol.Required("entry_id"): str,
        # One of the configured browser addresses; without it the main one.
        vol.Optional("url"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_login_url(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    entry = hass.config_entries.async_get_entry(msg["entry_id"])
    if (
        entry is None
        or entry.domain != DOMAIN
        or entry.state is not ConfigEntryState.LOADED
        or not entry.options.get(CONF_PANEL)
        or not entry.options.get(CONF_PANEL_URL)
    ):
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "not_found")
        return
    urls = _panel_urls(entry)
    panel_url = msg.get("url", urls[0])
    if panel_url not in urls:
        # Checked before any link exists: links only ever go to configured addresses.
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "unknown_url")
        return
    try:
        path = await entry.runtime_data.client.login_link()
    except (BridgeError, ProtocolError) as err:
        # Stable codes only (e.g. insufficient_scope), never server bodies or the token.
        connection.send_error(msg["id"], "login_link_failed", str(err))
        return
    connection.send_result(msg["id"], {"url": panel_url + path})
