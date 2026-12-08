"""One periodic read for all selected entities, with availability and auth handling."""

import logging
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .client import BridgeClient, BridgeError
from .const import (
    CONF_CATEGORIES,
    CONF_PERSON_ID,
    CONF_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)
from .protocol import ProtocolError, Snapshot

_LOGGER = logging.getLogger(__name__)


class GesundheitsakteCoordinator(DataUpdateCoordinator[Snapshot]):
    """The only polling client for a particular connection."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: BridgeClient):
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(
                seconds=entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
            ),
        )
        self.client = client
        self.person_id = entry.data[CONF_PERSON_ID]
        self.categories = tuple(entry.options.get(CONF_CATEGORIES, []))

    async def _async_update_data(self) -> Snapshot:
        try:
            return await self.client.snapshot(self.person_id, self.categories)
        except BridgeError as err:
            if err.auth_failed:
                raise ConfigEntryAuthFailed(
                    "Gesundheitsakte access has been revoked or is no longer permitted"
                ) from None
            raise UpdateFailed(
                f"Gesundheitsakte bridge unavailable ({err.code})"
            ) from None
        except ProtocolError as err:
            if str(err) == "person_changed":
                raise ConfigEntryAuthFailed(
                    "Gesundheitsakte token refers to a different person"
                ) from None
            raise UpdateFailed(
                "Gesundheitsakte returned an incompatible response"
            ) from None
