"""Native Home Assistant integration for Gesundheitsakte (local, opt-in and person-bound)."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .client import BridgeClient
from .const import CONF_ALLOW_HTTP, CONF_BASE_URL, CONF_TOKEN, DOMAIN
from .coordinator import GesundheitsakteCoordinator
from .panel import (
    async_register_entry_panel,
    async_remove_entry_panel,
    async_setup_panel_support,
)
from .protocol import ProtocolError
from .services import async_setup_services

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    async_setup_services(hass)
    await async_setup_panel_support(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    # SSL checks are deliberately not configurable off for https: even self-signed endpoints need a trusted CA.
    try:
        client = BridgeClient(
            async_get_clientsession(hass, verify_ssl=True),
            entry.data[CONF_BASE_URL],
            entry.data[CONF_TOKEN],
            allow_http=entry.data.get(CONF_ALLOW_HTTP, False),
        )
    except ProtocolError as err:
        if str(err) == "invalid_auth":
            raise ConfigEntryAuthFailed("Invalid Gesundheitsakte token") from None
        raise ConfigEntryNotReady(
            "Invalid Gesundheitsakte connection configuration"
        ) from None
    coordinator = GesundheitsakteCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await async_register_entry_panel(hass, entry)
    return True


async def _async_reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    async_remove_entry_panel(hass, entry)
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
