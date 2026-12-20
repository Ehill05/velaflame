"""Velaflame candles in Home Assistant (local first, cloud fallback)."""

from __future__ import annotations

import pathlib

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .coordinator import VelaflameCoordinator

CARD_URL = "/velaflame_static/velaflame-card.js"
CARD_VERSION = "0.2.1"

PLATFORMS = [Platform.LIGHT, Platform.SELECT, Platform.NUMBER, Platform.SENSOR]

type VelaflameConfigEntry = ConfigEntry[VelaflameCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: VelaflameConfigEntry) -> bool:
    await _register_card(hass)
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


async def _register_card(hass: HomeAssistant) -> None:
    """Serve the Velaflame dashboard card and load it on every dashboard (once)."""
    store = hass.data.setdefault(DOMAIN, {})
    if store.get("card"):
        return
    path = pathlib.Path(__file__).parent / "frontend" / "velaflame-card.js"
    await hass.http.async_register_static_paths([StaticPathConfig(CARD_URL, str(path), cache_headers=False)])
    # The version query busts browser caches after an update.
    add_extra_js_url(hass, f"{CARD_URL}?v={CARD_VERSION}")
    store["card"] = True
