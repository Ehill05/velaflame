"""Diagnostics download, with secrets removed."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .const import CONF_EMAIL, CONF_PASSWORD, CONF_REFRESH_TOKEN

REDACT = {CONF_EMAIL, CONF_PASSWORD, CONF_REFRESH_TOKEN, "pop", "POP", "TZ", "TZ-POSIX"}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry) -> dict[str, Any]:
    coord = entry.runtime_data
    return {
        "entry": async_redact_data(dict(entry.data), REDACT | {"nodes"}),
        "options": dict(entry.options),
        "candles": {
            nid[:6]: async_redact_data(
                {"name": c.name, "online": c.online, "via": c.via, "fw": c.fw_version, "params": c.params},
                REDACT,
            )
            for nid, c in coord.candles.items()
        },
    }
