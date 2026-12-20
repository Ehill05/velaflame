"""Diagnostic: how HA is reaching each candle right now."""

from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import VelaflameEntity


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    coord = entry.runtime_data
    async_add_entities(ConnectionSensor(coord, nid) for nid in coord.candles)


class ConnectionSensor(VelaflameEntity, SensorEntity):
    _attr_translation_key = "connection"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["local", "cloud", "none"]
    _attr_icon = "mdi:lan-connect"

    def __init__(self, coordinator, node_id: str) -> None:
        super().__init__(coordinator, node_id, "connection")

    @property
    def available(self) -> bool:
        return self.coordinator.last_update_success

    @property
    def native_value(self) -> str:
        return self.candle.via
