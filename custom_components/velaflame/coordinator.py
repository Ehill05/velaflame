"""Keeps every candle's state fresh, preferring the LAN over the cloud.

Each poll reads candles that have a known LAN address directly. Any candle
that can't be read locally is filled in from one cloud call (rate-limited),
unless the entry is set to local only. Writes go the same way: LAN first,
cloud if that fails.

LAN addresses come from mDNS (_esp_local_ctrl._tcp, TXT node_id), or from a
manual address in the options when mDNS doesn't cross your network.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from homeassistant.components import zeroconf
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_create_clientsession, async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from zeroconf import ServiceStateChange
from zeroconf.asyncio import AsyncServiceBrowser, AsyncServiceInfo

from .cloud import CloudAuthError, CloudError, VelaflameCloud
from .const import (
    CLOUD_POLL, CONF_EMAIL, CONF_HOSTS, CONF_LOCAL_ONLY, CONF_NODES, CONF_PASSWORD,
    CONF_REFRESH_TOKEN, DEVICE, DOMAIN, LOCAL_POLL, MDNS_TYPE,
)
from .local import DEFAULT_PORT, LocalControlClient, LocalControlError

_LOGGER = logging.getLogger(__name__)


@dataclass
class Candle:
    node_id: str
    name: str
    pop: str
    config: dict[str, Any] = field(default_factory=dict)   # RainMaker node config
    params: dict[str, Any] = field(default_factory=dict)   # latest params
    online: bool = False
    via: str = "none"                                       # "local", "cloud" or "none"
    fw_version: str | None = None
    local: LocalControlClient | None = None

    @property
    def device_params(self) -> dict[str, Any]:
        return self.params.get(DEVICE, {})

    def param_config(self, name: str) -> dict[str, Any]:
        for dev in self.config.get("devices", []):
            if dev.get("name") == DEVICE:
                for p in dev.get("params", []):
                    if p.get("name") == name:
                        return p
        return {}


class VelaflameCoordinator(DataUpdateCoordinator[dict[str, Candle]]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, _LOGGER, name=DOMAIN, update_interval=timedelta(seconds=LOCAL_POLL))
        self.entry = entry
        self.cloud = VelaflameCloud(
            async_get_clientsession(hass), entry.data[CONF_EMAIL],
            entry.data.get(CONF_PASSWORD), entry.data.get(CONF_REFRESH_TOKEN),
        )
        # Own session for the LAN: candles track sessions per socket/cookie.
        self._lan_http = async_create_clientsession(hass, auto_cleanup=True)
        self.candles: dict[str, Candle] = {
            nid: Candle(nid, info.get("name") or nid, info.get("pop", ""),
                        config=info.get("config") or {})
            for nid, info in entry.data.get(CONF_NODES, {}).items()
        }
        self._mdns: dict[str, tuple[str, int]] = {}
        self._browser: AsyncServiceBrowser | None = None
        self._last_cloud = 0.0
        self._cloud_cache: dict[str, dict[str, Any]] = {}

    @property
    def local_only(self) -> bool:
        return bool(self.entry.options.get(CONF_LOCAL_ONLY, False))

    # ---- discovery -------------------------------------------------------

    async def async_start_discovery(self) -> None:
        zc = await zeroconf.async_get_async_instance(self.hass)
        self._browser = AsyncServiceBrowser(zc.zeroconf, MDNS_TYPE, handlers=[self._on_service])

    async def async_stop(self) -> None:
        if self._browser:
            await self._browser.async_cancel()
            self._browser = None

    def _on_service(self, zeroconf, service_type, name, state_change) -> None:  # noqa: ANN001
        if state_change in (ServiceStateChange.Added, ServiceStateChange.Updated):
            self.hass.async_create_task(self._resolve(zeroconf, service_type, name))

    async def _resolve(self, zc, service_type: str, name: str) -> None:  # noqa: ANN001
        info = AsyncServiceInfo(service_type, name)
        if not await info.async_request(zc, 3000):
            return
        node_id = (info.properties or {}).get(b"node_id")
        addrs = info.parsed_addresses()
        if not node_id or not addrs:
            return
        node_id = node_id.decode(errors="ignore")
        self._mdns[node_id] = (addrs[0], info.port or DEFAULT_PORT)
        _LOGGER.debug("Found candle %s on the LAN", self.candles.get(node_id, node_id))

    def _address(self, node_id: str) -> tuple[str, int] | None:
        manual = (self.entry.options.get(CONF_HOSTS) or {}).get(node_id)
        if manual:
            host, _, port = manual.partition(":")
            return host.strip(), int(port) if port.strip().isdigit() else DEFAULT_PORT
        return self._mdns.get(node_id)

    def _local(self, candle: Candle) -> LocalControlClient | None:
        addr = self._address(candle.node_id)
        if not addr or not candle.pop:
            return None
        if candle.local is None:
            candle.local = LocalControlClient(self._lan_http, addr[0], addr[1], candle.pop)
        else:
            candle.local.set_address(*addr)
        return candle.local

    # ---- polling ---------------------------------------------------------

    async def _async_update_data(self) -> dict[str, Candle]:
        need_cloud: list[Candle] = []

        async def read_local(c: Candle) -> None:
            client = self._local(c)
            if client is None:
                need_cloud.append(c)
                return
            try:
                c.params = await client.async_get_params()
                c.online, c.via = True, "local"
            except LocalControlError as err:
                _LOGGER.debug("LAN read failed for %s: %s", c.name, err)
                need_cloud.append(c)

        await asyncio.gather(*(read_local(c) for c in self.candles.values()))

        first_run = self._last_cloud == 0.0
        # Local-only still reads the cloud once at start for names and config.
        if first_run or (need_cloud and not self.local_only):
            await self._refresh_cloud(force=first_run)
        missing = {c.node_id for c in need_cloud}
        for c in self.candles.values():
            if c.node_id not in missing:
                # Config, firmware and the PoP only come from the cloud.
                self._apply_cloud(c, use_params=False)
            elif self.local_only:
                c.online, c.via = False, "none"
            else:
                self._apply_cloud(c, use_params=True)
        return self.candles

    async def _refresh_cloud(self, force: bool = False) -> None:
        if not force and time.monotonic() - self._last_cloud < CLOUD_POLL:
            return
        self._last_cloud = time.monotonic()   # also spaces out retries after a failure
        try:
            nodes = await self.cloud.async_get_nodes()
        except CloudAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except CloudError as err:
            if force and not any(c.online for c in self.candles.values()):
                raise UpdateFailed(str(err)) from err
            _LOGGER.debug("Cloud read failed: %s", err)
            return
        self._cloud_cache = {n.get("id") or n.get("node_id"): n for n in nodes}
        for nid, node in self._cloud_cache.items():
            if nid not in self.candles and _is_candle(node):
                # A candle added in the app after setup.
                self.candles[nid] = Candle(nid, nid, "")

    def _apply_cloud(self, c: Candle, use_params: bool) -> None:
        node = self._cloud_cache.get(c.node_id)
        if not node:
            if use_params:
                c.online, c.via = False, "none"
            return
        c.config = node.get("config") or c.config
        c.fw_version = (c.config.get("info") or {}).get("fw_version")
        params = node.get("params") or {}
        pop = (params.get("Local Control") or {}).get("POP")
        if pop and pop != c.pop:
            c.pop = pop
            c.local = None
        name = (params.get(DEVICE) or {}).get("Name")
        if name:
            c.name = name
        if use_params:
            c.params = params
            c.online = bool(((node.get("status") or {}).get("connectivity") or {}).get("connected"))
            c.via = "cloud" if c.online else "none"

    # ---- writes ----------------------------------------------------------

    async def async_set(self, node_id: str, values: dict[str, Any]) -> None:
        """Set Velaflame device params, e.g. {"Power": True}."""
        c = self.candles[node_id]
        payload = {DEVICE: values}
        client = self._local(c)
        done = False
        if client is not None:
            try:
                await client.async_set_params(payload)
                done = True
            except LocalControlError as err:
                _LOGGER.debug("LAN write failed for %s: %s", c.name, err)
        if not done:
            if self.local_only:
                raise HomeAssistantError(f"{c.name} isn't reachable on your network")
            try:
                await self.cloud.async_set_params(node_id, payload)
            except CloudError as err:
                raise HomeAssistantError(f"Couldn't update {c.name}: {err}") from err
        c.params.setdefault(DEVICE, {}).update(values)
        self.async_set_updated_data(self.candles)


def _is_candle(node: dict[str, Any]) -> bool:
    for dev in (node.get("config") or {}).get("devices", []):
        if dev.get("name") == DEVICE:
            return True
    return False


def nodes_from_cloud(nodes: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Pick out the candles and what setup stores for each."""
    out: dict[str, dict[str, Any]] = {}
    for n in nodes:
        if not _is_candle(n):
            continue
        params = n.get("params") or {}
        nid = n.get("id") or n.get("node_id")
        out[nid] = {
            "name": (params.get(DEVICE) or {}).get("Name") or nid,
            "pop": (params.get("Local Control") or {}).get("POP", ""),
            "config": n.get("config") or {},
        }
    return out
