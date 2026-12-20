"""Velaflame cloud client (Velaflame's private ESP RainMaker deployment).

Used at setup to list the candles and read each one's local-control PoP,
and as a fallback whenever a candle can't be reached on the LAN.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import aiohttp

from .const import CLOUD_BASE

TIMEOUT = 20
# Access tokens last an hour; refresh a little early.
TOKEN_LIFETIME = 50 * 60


class CloudError(Exception):
    """The cloud could not be reached or refused the request."""


class CloudAuthError(CloudError):
    """The email/password or refresh token was refused."""


class VelaflameCloud:
    def __init__(self, session: aiohttp.ClientSession, email: str, password: str | None = None,
                 refresh_token: str | None = None) -> None:
        self._http = session
        self._email = email
        self._password = password
        self.refresh_token = refresh_token
        self._access: str | None = None
        self._access_at = 0.0
        self._lock = asyncio.Lock()

    async def _request(self, method: str, path: str, *, token: str | None = None,
                       json_body: Any = None) -> Any:
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = token
        try:
            async with self._http.request(
                method, CLOUD_BASE + path, json=json_body, headers=headers,
                timeout=aiohttp.ClientTimeout(total=TIMEOUT),
            ) as resp:
                try:
                    data = await resp.json(content_type=None)
                except ValueError:
                    data = {}
                if resp.status in (400, 401) and path.startswith("/login"):
                    raise CloudAuthError((data or {}).get("description", "login refused"))
                if resp.status == 401:
                    raise CloudAuthError("token refused")
                if resp.status >= 400:
                    raise CloudError(f"HTTP {resp.status}: {(data or {}).get('description', '')}")
                return data
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise CloudError(f"cannot reach Velaflame cloud: {err}") from err

    async def async_login(self) -> None:
        """Log in with the password, keeping the refresh token for later."""
        data = await self._request(
            "POST", "/login2", json_body={"user_name": self._email, "password": self._password}
        )
        self.refresh_token = data.get("refreshtoken")
        self._access = data.get("accesstoken")
        self._access_at = time.monotonic()

    async def _token(self) -> str:
        async with self._lock:
            if self._access and time.monotonic() - self._access_at < TOKEN_LIFETIME:
                return self._access
            if not self.refresh_token:
                await self.async_login()
            else:
                try:
                    data = await self._request(
                        "POST", "/login2",
                        json_body={"user_name": self._email, "refreshtoken": self.refresh_token},
                    )
                    self._access = data.get("accesstoken")
                    self._access_at = time.monotonic()
                except CloudAuthError:
                    if not self._password:
                        raise
                    await self.async_login()
            if not self._access:
                raise CloudAuthError("no access token in login reply")
            return self._access

    async def _authed(self, method: str, path: str, json_body: Any = None) -> Any:
        try:
            return await self._request(method, path, token=await self._token(), json_body=json_body)
        except CloudAuthError:
            # Token may have expired early; get a fresh one and try once more.
            self._access = None
            return await self._request(method, path, token=await self._token(), json_body=json_body)

    async def async_get_nodes(self) -> list[dict[str, Any]]:
        """Every node with config, params and connectivity."""
        nodes: list[dict[str, Any]] = []
        path = "/user/nodes?node_details=true"
        while path:
            page = await self._authed("GET", path)
            nodes.extend(page.get("node_details", []))
            nxt = page.get("next_id")
            path = f"/user/nodes?node_details=true&start_id={nxt}" if nxt else ""
        return nodes

    async def async_set_params(self, node_id: str, payload: dict[str, Any]) -> None:
        reply = await self._authed(
            "PUT", "/user/nodes/params", [{"node_id": node_id, "payload": payload}]
        )
        if isinstance(reply, list):
            for item in reply:
                if item.get("status") not in (None, "success"):
                    raise CloudError(item.get("description", "set refused"))
