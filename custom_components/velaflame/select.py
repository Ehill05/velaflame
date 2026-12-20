"""Wick animation (the flame shape) as a select."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import P_WICK_MODE
from .entity import VelaflameEntity


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    coord = entry.runtime_data
    async_add_entities(
        WickSelect(coord, nid) for nid, c in coord.candles.items() if c.param_config(P_WICK_MODE)
    )


class WickSelect(VelaflameEntity, SelectEntity):
    _attr_translation_key = "wick_animation"
    _attr_icon = "mdi:fire"

    def __init__(self, coordinator, node_id: str) -> None:
        super().__init__(coordinator, node_id, "wick_animation")

    @property
    def options(self) -> list[str]:
        return list(self.candle.param_config(P_WICK_MODE).get("valid_strs") or [])

    @property
    def current_option(self) -> str | None:
        return self.param(P_WICK_MODE)

    async def async_select_option(self, option: str) -> None:
        await self.write(**{P_WICK_MODE: option})
