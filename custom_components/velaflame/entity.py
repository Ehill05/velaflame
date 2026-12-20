"""Base entity: one HA device per candle."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import Candle, VelaflameCoordinator


class VelaflameEntity(CoordinatorEntity[VelaflameCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: VelaflameCoordinator, node_id: str, key: str) -> None:
        super().__init__(coordinator)
        self.node_id = node_id
        self._attr_unique_id = f"{node_id}_{key}"
        c = self.candle
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, node_id)},
            name=c.name,
            manufacturer="Velaflame",
            model=(c.config.get("info") or {}).get("model", "Velaflame candle"),
            sw_version=c.fw_version or (c.config.get("info") or {}).get("fw_version"),
        )

    @property
    def candle(self) -> Candle:
        return self.coordinator.candles[self.node_id]

    @property
    def available(self) -> bool:
        return super().available and self.candle.online

    def param(self, name: str) -> Any:
        return self.candle.device_params.get(name)

    async def write(self, **values: Any) -> None:
        await self.coordinator.async_set(self.node_id, values)
