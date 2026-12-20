"""The candle itself: power, colour, brightness and light animation."""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS, ATTR_EFFECT, ATTR_HS_COLOR, ColorMode, LightEntity, LightEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import P_HUE, P_INTENSITY, P_LIGHT_MODE, P_POWER, P_SAT
from .entity import VelaflameEntity

NO_EFFECT = "None"


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    coord = entry.runtime_data
    async_add_entities(VelaflameLight(coord, nid) for nid in coord.candles)


class VelaflameLight(VelaflameEntity, LightEntity):
    _attr_name = None  # the device name
    _attr_color_mode = ColorMode.HS
    _attr_supported_color_modes = {ColorMode.HS}
    _attr_supported_features = LightEntityFeature.EFFECT

    def __init__(self, coordinator, node_id: str) -> None:
        super().__init__(coordinator, node_id, "light")

    @property
    def is_on(self) -> bool | None:
        v = self.param(P_POWER)
        return None if v is None else bool(v)

    @property
    def brightness(self) -> int | None:
        v = self.param(P_INTENSITY)
        return None if v is None else max(1, round(int(v) * 255 / 100))

    @property
    def hs_color(self) -> tuple[float, float] | None:
        h, s = self.param(P_HUE), self.param(P_SAT)
        return None if h is None or s is None else (float(h) % 360, float(s))

    @property
    def effect_list(self) -> list[str] | None:
        modes = self.candle.param_config(P_LIGHT_MODE).get("valid_strs")
        return list(modes) if modes else None

    @property
    def effect(self) -> str | None:
        return self.param(P_LIGHT_MODE)

    async def async_turn_on(self, **kwargs: Any) -> None:
        values: dict[str, Any] = {P_POWER: True}
        if ATTR_BRIGHTNESS in kwargs:
            values[P_INTENSITY] = max(1, round(kwargs[ATTR_BRIGHTNESS] * 100 / 255))
        if ATTR_HS_COLOR in kwargs:
            h, s = kwargs[ATTR_HS_COLOR]
            values[P_HUE] = int(round(h)) % 360
            values[P_SAT] = int(round(s))
        if ATTR_EFFECT in kwargs:
            values[P_LIGHT_MODE] = kwargs[ATTR_EFFECT]
        await self.write(**values)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.write(**{P_POWER: False})
