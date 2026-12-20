"""Velaflame candles in Home Assistant (local first, cloud fallback)."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .coordinator import VelaflameCoordinator

PLATFORMS = [Platform.LIGHT, Platform.SELECT, Platform.NUMBER, Platform.SENSOR]

type VelaflameConfigEntry = ConfigEntry[VelaflameCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: VelaflameConfigEntry) -> bool:
    coordinator = VelaflameCoordinator(hass, entry)
    await coordinator.async_start_discovery()
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    entry.async_on_unload(entry.add_update_listener(_reload_on_options))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: VelaflameConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        await entry.runtime_data.async_stop()
    return ok


async def _reload_on_options(hass: HomeAssistant, entry: VelaflameConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
