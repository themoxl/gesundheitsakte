"""Latest verified values and counts, dynamically created from selected categories."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_PERSON_ID, CONF_PERSON_LABEL, DOMAIN
from .coordinator import GesundheitsakteCoordinator
from .protocol import SensorValue, instance_id, safe_link


def device_info(
    entry: ConfigEntry, coordinator: GesundheitsakteCoordinator
) -> DeviceInfo:
    return DeviceInfo(
        identifiers={
            (
                DOMAIN,
                entry.unique_id
                or instance_id(coordinator.client.base_url, entry.data[CONF_PERSON_ID]),
            )
        },
        name=f"Gesundheitsakte – {entry.data[CONF_PERSON_LABEL]}",
        manufacturer="Gesundheitsakte",
        model="v1 API",
        configuration_url=coordinator.client.base_url,
    )


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: GesundheitsakteCoordinator = entry.runtime_data
    known: set[str] = set()

    @callback
    def sync_entities() -> None:
        entities = []
        for key, row in coordinator.data.sensors.items():
            if key not in known:
                known.add(key)
                entities.append(GesundheitsakteSensor(coordinator, entry, row))
        if "ha.ai" in coordinator.data.status.capabilities and "__ai_mode" not in known:
            known.add("__ai_mode")
            entities.append(AiModeSensor(coordinator, entry))
        if entities:
            async_add_entities(entities)

    sync_entities()
    entry.async_on_unload(coordinator.async_add_listener(sync_entities))


class GesundheitsakteSensor(
    CoordinatorEntity[GesundheitsakteCoordinator], SensorEntity
):
    """A measurement or count: no report text, no full document, no extrapolated values."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: GesundheitsakteCoordinator,
        entry: ConfigEntry,
        row: SensorValue,
    ):
        super().__init__(coordinator)
        self._key = row.id
        self._attr_unique_id = f"{entry.unique_id or entry.entry_id}_{row.id}"
        self._attr_name = row.label
        self._attr_device_info = device_info(entry, coordinator)
        if row.id == "reminders_next_due":
            self._attr_device_class = SensorDeviceClass.TIMESTAMP

    @property
    def available(self) -> bool:
        return bool(super().available and self._key in self.coordinator.data.sensors)

    @property
    def native_value(self):
        row = self.coordinator.data.sensors.get(self._key)
        if row is None:
            return None
        if self._key == "reminders_next_due":
            return datetime.fromisoformat(row.at) if row.at else None
        # HA sensors do not accept bool native values; preserve the meaning as a textual state.
        if isinstance(row.value, bool):
            return "on" if row.value else "off"
        return row.value

    @property
    def native_unit_of_measurement(self):
        row = self.coordinator.data.sensors.get(self._key)
        return (
            row.unit
            if row
            and self._key != "reminders_next_due"
            and (row.value is None or type(row.value) in (float, int))
            else None
        )

    @property
    def extra_state_attributes(self):
        if not self.available:
            return {}
        row = self.coordinator.data.sensors[self._key]
        attrs = {"category": row.category}
        if row.at:
            attrs["measured_at"] = row.at
        if row.unit and isinstance(row.value, str):
            attrs["recorded_unit"] = row.unit
        if (link := safe_link(self.coordinator.client.base_url, row.path)) is not None:
            attrs["source_url"] = link
        return attrs


class AiModeSensor(CoordinatorEntity[GesundheitsakteCoordinator], SensorEntity):
    """Expose availability only, never prompts or replies as persistent states."""

    _attr_has_entity_name = True
    _attr_translation_key = "ai_mode"

    def __init__(self, coordinator: GesundheitsakteCoordinator, entry: ConfigEntry):
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.unique_id or entry.entry_id}_ai_mode"
        self._attr_device_info = device_info(entry, coordinator)

    @property
    def available(self) -> bool:
        return bool(
            super().available and "ha.ai" in self.coordinator.data.status.capabilities
        )

    @property
    def native_value(self) -> str | None:
        return self.coordinator.data.status.ai_mode if self.available else None
