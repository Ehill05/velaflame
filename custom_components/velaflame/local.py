"""ESP RainMaker local control client (esp_local_ctrl over HTTP, security 1).

Velaflame candles run ESP RainMaker with Local Control on, security type 1:
an X25519 key exchange whose shared key is XORed with SHA-256 of the
candle's PoP, then AES-256-CTR. The PoP is read from the cloud once, at setup.

Protocol, as in esp-idf's protocomm and esp_local_ctrl:
  POST /esp_local_ctrl/session  SessionData (plaintext handshake, 2 steps)
  POST /esp_local_ctrl/control  LocalCtrlMessage (encrypted)
RainMaker exposes two properties: "config" (node config JSON, read-only)
and "params" (node params JSON, read/write).

The candle holds one session at a time, tracked by socket or cookie, so a
phone app talking to it locally can end ours. Every call re-handshakes once
and retries when the session has gone away.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from typing import Any

import aiohttp
from cryptography.hazmat.primitives.asymmetric.x25519 import (
    X25519PrivateKey,
    X25519PublicKey,
)
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from . import pb

_LOGGER = logging.getLogger(__name__)

SESSION_PATH = "/esp_local_ctrl/session"
CONTROL_PATH = "/esp_local_ctrl/control"
DEFAULT_PORT = 8080
TIMEOUT = 8

# LocalCtrlMsgType
_CMD_GET_COUNT, _RESP_GET_COUNT = 0, 1
_CMD_GET_VALS, _RESP_GET_VALS = 4, 5
_CMD_SET_VALS, _RESP_SET_VALS = 6, 7

_STATUS = {
    0: "Success", 1: "InvalidSecScheme", 2: "InvalidProto", 3: "TooManySessions",
    4: "InvalidArgument", 5: "InternalError", 6: "CryptoError", 7: "InvalidSession",
}


class LocalControlError(Exception):
    """The candle could not be reached or refused the request."""


class Sec1Session:
    """Security 1 handshake and the shared AES-CTR stream."""

    def __init__(self, pop: str) -> None:
        self._pop = pop.encode()
        self._priv = X25519PrivateKey.generate()
        self.client_pub = self._priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        self._device_pub = b""
        self._stream = None

    def cmd0(self) -> bytes:
        sc0 = pb.field_bytes(1, self.client_pub)
        sec1 = pb.field_varint(1, 0) + pb.field_bytes(20, sc0, always=True)
        return pb.field_varint(2, 1) + pb.field_bytes(11, sec1, always=True)

    def handle_resp0(self, data: bytes) -> bytes:
        """Take SessionResp0 and return the Cmd1 to send."""
        sr0 = self._sec1_part(data, 21)
        status = pb.first(sr0, 1, 0)
        if status:
            raise LocalControlError(f"handshake refused: {_STATUS.get(status, status)}")
        self._device_pub = pb.first(sr0, 2, b"")
        device_random = pb.first(sr0, 3, b"")
        if len(self._device_pub) != 32 or len(device_random) != 16:
            raise LocalControlError("unexpected handshake reply")
        shared = self._priv.exchange(X25519PublicKey.from_public_bytes(self._device_pub))
        if self._pop:
            digest = hashlib.sha256(self._pop).digest()
            shared = bytes(a ^ b for a, b in zip(shared, digest))
        # One CTR stream serves both directions, in strict request/reply order.
        self._stream = Cipher(algorithms.AES(shared), modes.CTR(device_random)).encryptor()
        verify = self.crypt(self._device_pub)
        sc1 = pb.field_bytes(2, verify)
        sec1 = pb.field_varint(1, 2) + pb.field_bytes(22, sc1, always=True)
        return pb.field_varint(2, 1) + pb.field_bytes(11, sec1, always=True)

    def handle_resp1(self, data: bytes) -> None:
        sr1 = self._sec1_part(data, 23)
        status = pb.first(sr1, 1, 0)
        if status:
            raise LocalControlError(f"handshake refused: {_STATUS.get(status, status)}")
        if self.crypt(pb.first(sr1, 3, b"")) != self.client_pub:
            raise LocalControlError("wrong PoP (candle did not prove the shared key)")

    def crypt(self, data: bytes) -> bytes:
        if self._stream is None:
            raise LocalControlError("no session")
        return self._stream.update(data)

    @staticmethod
    def _sec1_part(data: bytes, field: int) -> dict[int, list]:
        try:
            sec1 = pb.decode(pb.first(pb.decode(data), 11, b""))
            return pb.decode(pb.first(sec1, field, b""))
        except ValueError as err:
            raise LocalControlError(f"bad handshake reply: {err}") from err


class LocalControlClient:
    """Reads and writes one candle's params over the LAN."""

    def __init__(self, session: aiohttp.ClientSession, host: str, port: int, pop: str) -> None:
        self._http = session
        self.host = host
        self.port = port
        self._pop = pop
        self._sec: Sec1Session | None = None
        self._cookie: str | None = None
        self._params_index: int | None = None
        self._lock = asyncio.Lock()

    @property
    def base(self) -> str:
        return f"http://{self.host}:{self.port}"

    def set_address(self, host: str, port: int) -> None:
        if (host, port) != (self.host, self.port):
            self.host, self.port = host, port
            self._reset()

    def _reset(self) -> None:
        self._sec = None
        self._cookie = None

    async def _post(self, path: str, body: bytes) -> bytes:
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "text/plain",
        }
        if self._cookie:
            headers["Cookie"] = self._cookie
        try:
            async with self._http.post(
                self.base + path, data=body, headers=headers,
                timeout=aiohttp.ClientTimeout(total=TIMEOUT),
            ) as resp:
                cookie = resp.headers.get("Set-Cookie")
                if cookie:
                    self._cookie = cookie.split(";", 1)[0].strip()
                data = await resp.read()
                if resp.status != 200:
                    raise LocalControlError(f"HTTP {resp.status} on {path}")
                return data
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise LocalControlError(f"cannot reach candle: {err}") from err

    async def _handshake(self) -> None:
        self._reset()
        sec = Sec1Session(self._pop)
        cmd1 = sec.handle_resp0(await self._post(SESSION_PATH, sec.cmd0()))
        sec.handle_resp1(await self._post(SESSION_PATH, cmd1))
        self._sec = sec

    async def _control(self, msg: bytes) -> dict[int, list]:
        """Send one LocalCtrlMessage; re-handshake once if the session is gone."""
        for attempt in (1, 2):
            try:
                if self._sec is None:
                    await self._handshake()
                assert self._sec is not None
                reply = await self._post(CONTROL_PATH, self._sec.crypt(msg))
                return pb.decode(self._sec.crypt(reply))
            except (LocalControlError, ValueError) as err:
                # A broken stream decodes as junk; either way start over.
                self._reset()
                if attempt == 2:
                    raise LocalControlError(str(err)) from err
                _LOGGER.debug("Local session to candle lost (%s); reconnecting", err)
        raise LocalControlError("unreachable")

    @staticmethod
    def _check(resp: dict[int, list], field: int) -> dict[int, list]:
        part = pb.decode(pb.first(resp, field, b""))
        status = pb.first(part, 1, 0)
        if status:
            raise LocalControlError(f"candle replied {_STATUS.get(status, status)}")
        return part

    async def _find_params_index(self) -> int:
        count_msg = pb.field_varint(1, _CMD_GET_COUNT) + pb.field_bytes(10, b"", always=True)
        count = pb.first(self._check(await self._control(count_msg), 11), 2, 0)
        # One property per request, as Espressif's client does: "config" is
        # large and reading everything at once can overflow the candle's buffer.
        for idx in range(count):
            props = await self._get_values(pb._varint(idx))
            if props and pb.first(props[0], 2, b"") == b"params":
                return idx
        raise LocalControlError("candle has no 'params' property")

    async def _get_values(self, packed_indices: bytes) -> list[dict[int, list]]:
        cmd = pb.field_bytes(1, packed_indices)
        msg = pb.field_varint(1, _CMD_GET_VALS) + pb.field_bytes(12, cmd, always=True)
        part = self._check(await self._control(msg), 13)
        return [pb.decode(p) for p in part.get(2, [])]

    async def async_get_params(self) -> dict[str, Any]:
        async with self._lock:
            if self._params_index is None:
                self._params_index = await self._find_params_index()
            props = await self._get_values(pb._varint(self._params_index))
            if not props:
                raise LocalControlError("empty params reply")
            raw = pb.first(props[0], 5, b"")
            try:
                return json.loads(raw.decode())
            except (UnicodeDecodeError, ValueError) as err:
                raise LocalControlError(f"bad params JSON: {err}") from err

    async def async_set_params(self, payload: dict[str, Any]) -> None:
        async with self._lock:
            if self._params_index is None:
                self._params_index = await self._find_params_index()
            value = pb.field_varint(1, self._params_index) + pb.field_bytes(
                2, json.dumps(payload, separators=(",", ":")).encode(), always=True
            )
            cmd = pb.field_bytes(1, value, always=True)
            msg = pb.field_varint(1, _CMD_SET_VALS) + pb.field_bytes(14, cmd, always=True)
            self._check(await self._control(msg), 15)
