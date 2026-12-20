"""A pretend Velaflame candle for testing local control without hardware.

Speaks esp_local_ctrl over HTTP with protocomm security 1, the way the
candle firmware does (esp-idf protocomm_httpd + security1.c), using
Espressif's own generated protobuf modules from esp-rainmaker-cli so the
wire format doesn't come from the integration's hand-rolled encoder.

Needs: pip install esp-rainmaker-cli aiohttp cryptography
"""

from __future__ import annotations

import hashlib
import json
import os
import random

from aiohttp import web
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from rmaker_tools.rmaker_local_ctrl import esp_local_ctrl_pb2 as lc
from rmaker_tools.rmaker_prov.protocomm.python import sec1_pb2, session_pb2

CONFIG = {"node_id": "TESTNODE", "info": {"fw_version": "2.0.1"}, "devices": [{"name": "Velaflame"}]}


class FakeCandle:
    def __init__(self, pop: str) -> None:
        self.pop = pop.encode()
        self.params = {
            "Velaflame": {"Name": "Test", "Power": True, "Hue": 15, "Saturation": 63, "Intensity": 12,
                          "Light Animation Mode": "Flicker", "Wick Animation Mode": "Natural",
                          "Speed": 37, "Scale": 58, "Fermata": 50, "Hue Split": 0},
            "Local Control": {"POP": pop, "Type": 1},
        }
        # Like esp_local_ctrl: one session at a time, keyed by a cookie.
        self.session_id: int | None = None
        self.stream = None
        self._pending = None  # (device_pub, client_pub) between cmd0 and cmd1
        self.handshakes = 0
        self.sets: list[dict] = []
        self.props = [("config", 1, 1), ("params", 2, 0)]  # name, type, flags

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_post("/esp_local_ctrl/session", self.session)
        app.router.add_post("/esp_local_ctrl/control", self.control)
        return app

    def drop_session(self) -> None:
        """What happens when another client (the phone app) takes over."""
        self.session_id, self.stream = None, None

    async def session(self, request: web.Request) -> web.Response:
        body = await request.read()
        req = session_pb2.SessionData()
        req.ParseFromString(body)
        resp = session_pb2.SessionData(sec_ver=session_pb2.SecScheme1)
        if req.sec1.msg == sec1_pb2.Session_Command0:
            priv = X25519PrivateKey.generate()
            dev_pub = priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
            client_pub = req.sec1.sc0.client_pubkey
            shared = priv.exchange(X25519PublicKey.from_public_bytes(client_pub))
            digest = hashlib.sha256(self.pop).digest()
            shared = bytes(a ^ b for a, b in zip(shared, digest))
            rand = os.urandom(16)
            self.stream = Cipher(algorithms.AES(shared), modes.CTR(rand)).encryptor()
            self._pending = (dev_pub, client_pub)
            self.session_id = random.randint(1, 2**31)
            resp.sec1.msg = sec1_pb2.Session_Response0
            resp.sec1.sr0.status = 0
            resp.sec1.sr0.device_pubkey = dev_pub
            resp.sec1.sr0.device_random = rand
            r = web.Response(body=resp.SerializeToString())
            r.headers["Set-Cookie"] = f"session={self.session_id}"
            return r
        if req.sec1.msg == sec1_pb2.Session_Command1:
            if not self._valid(request) or not self._pending:
                return web.Response(status=400)
            dev_pub, client_pub = self._pending
            resp.sec1.msg = sec1_pb2.Session_Response1
            if self.stream.update(req.sec1.sc1.client_verify_data) != dev_pub:
                resp.sec1.sr1.status = 6  # CryptoError: wrong PoP
                self.drop_session()
                return web.Response(body=resp.SerializeToString())
            resp.sec1.sr1.status = 0
            resp.sec1.sr1.device_verify_data = self.stream.update(client_pub)
            self.handshakes += 1
            return web.Response(body=resp.SerializeToString())
        return web.Response(status=400)

    def _valid(self, request: web.Request) -> bool:
        return self.session_id is not None and request.headers.get("Cookie") == f"session={self.session_id}"

    async def control(self, request: web.Request) -> web.Response:
        if not self._valid(request) or self.stream is None:
            return web.Response(status=400, text="no session")
        msg = lc.LocalCtrlMessage()
        msg.ParseFromString(self.stream.update(await request.read()))
        out = lc.LocalCtrlMessage()
        if msg.msg == lc.TypeCmdGetPropertyCount:
            out.msg = lc.TypeRespGetPropertyCount
            out.resp_get_prop_count.status = 0
            out.resp_get_prop_count.count = len(self.props)
        elif msg.msg == lc.TypeCmdGetPropertyValues:
            out.msg = lc.TypeRespGetPropertyValues
            out.resp_get_prop_vals.status = 0
            for i in msg.cmd_get_prop_vals.indices:
                name, ptype, flags = self.props[i]
                val = CONFIG if name == "config" else self.params
                out.resp_get_prop_vals.props.add(
                    status=0, name=name, type=ptype, flags=flags, value=json.dumps(val).encode())
        elif msg.msg == lc.TypeCmdSetPropertyValues:
            out.msg = lc.TypeRespSetPropertyValues
            for pv in msg.cmd_set_prop_vals.props:
                if self.props[pv.index][2] & 1:
                    out.resp_set_prop_vals.status = 4
                    break
                change = json.loads(pv.value)
                self.sets.append(change)
                for dev, vals in change.items():
                    self.params.setdefault(dev, {}).update(vals)
            else:
                out.resp_set_prop_vals.status = 0
        return web.Response(body=self.stream.update(out.SerializeToString()))
