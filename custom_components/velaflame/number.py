"""Animation sliders: speed, scale, pause (Fermata) and hue split."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import P_FERMATA, P_HUE_SPLIT, P_SCALE, P_SPEED
from .entity import VelaflameEntity

# param name -> (translation key, icon, default min, default max)
SLIDERS = {
    P_SPEED: ("speed", "mdi:speedometer", 5, 100),
    P_SCALE: ("scale", "mdi:arrow-expand-vertical", 0, 100),
    P_FERMATA: ("fermata", "mdi:pause-circle-outline", 0, 100),
    P_HUE_SPLIT: ("hue_split", "mdi:palette", 0, 120),
}


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    coord = entry.runtime_data
    async_add_entities(
        VelaflameNumber(coord, nid, param)
        for nid, c in coord.candles.items()
        for param in SLIDERS
        if c.param_config(param)
    )


class VelaflameNumber(VelaflameEntity, NumberEntity):
    _attr_mode = NumberMode.SLIDER
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator, node_id: str, param: str) -> None:
        key, icon, lo, hi = SLIDERS[param]
        super().__init__(coordinator, node_id, key)
        self._param = param
        self._attr_translation_key = key
        self._attr_icon = icon
        bounds = self.candle.param_config(param).get("bounds") or {}
        self._attr_native_min_value = bounds.get("min", lo)
        self._attr_native_max_value = bounds.get("max", hi)
        self._attr_native_step = bounds.get("step", 1)

    @property
    def native_value(self) -> float | None:
        v = self.param(self._param)
        return None if v is None else float(v)

    async def async_set_native_value(self, value: float) -> None:
        await self.write(**{self._param: int(round(value))})
