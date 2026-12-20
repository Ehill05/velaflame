"""Local control client vs. a fake candle, cross-checked with Espressif's client.

Run from the repo root:
  pip install esp-rainmaker-cli aiohttp cryptography pytest pytest-asyncio
  python -m pytest tests/test_local_ctrl.py
"""

from __future__ import annotations

import asyncio
import importlib.util
import pathlib
import sys
import types

import aiohttp
import pytest
from aiohttp.test_utils import TestServer

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from fake_candle import FakeCandle  # noqa: E402


def _load_local():
    """Import local.py and pb.py without importing Home Assistant."""
    pkg = types.ModuleType("vf")
    pkg.__path__ = [str(ROOT / "custom_components" / "velaflame")]
    sys.modules["vf"] = pkg
    for name in ("pb", "local"):
        spec = importlib.util.spec_from_file_location(f"vf.{name}", ROOT / "custom_components" / "velaflame" / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[f"vf.{name}"] = mod
        spec.loader.exec_module(mod)
    return sys.modules["vf.local"]


local = _load_local()
POP = "1a2b3c4d"


@pytest.fixture
async def candle():
    fake = FakeCandle(POP)
    server = TestServer(fake.app(), host="127.0.0.1")
    await server.start_server()
    yield fake, server
    await server.close()


async def test_read_and_write(candle):
    fake, server = candle
    async with aiohttp.ClientSession() as http:
        client = local.LocalControlClient(http, "127.0.0.1", server.port, POP)
        params = await client.async_get_params()
        assert params["Velaflame"]["Hue"] == 15
        await client.async_set_params({"Velaflame": {"Power": False, "Hue": 200}})
        assert fake.sets == [{"Velaflame": {"Power": False, "Hue": 200}}]
        assert (await client.async_get_params())["Velaflame"]["Power"] is False
        assert fake.handshakes == 1  # one session reused for every call


async def test_reconnects_after_session_lost(candle):
    fake, server = candle
    async with aiohttp.ClientSession() as http:
        client = local.LocalControlClient(http, "127.0.0.1", server.port, POP)
        await client.async_get_params()
        fake.drop_session()  # e.g. the phone app connected
        await client.async_set_params({"Velaflame": {"Speed": 80}})
        assert fake.params["Velaflame"]["Speed"] == 80
        assert fake.handshakes == 2


async def test_wrong_pop(candle):
    _, server = candle
    async with aiohttp.ClientSession() as http:
        client = local.LocalControlClient(http, "127.0.0.1", server.port, "wrong")
        with pytest.raises(local.LocalControlError):
            await client.async_get_params()


async def test_espressif_client_agrees(candle):
    """Espressif's own esp-rainmaker-cli client works against the same fake.

    If it does, the fake behaves like a real candle, so our client passing
    against it means something.
    """
    fake, server = candle
    from rmaker_tools.common.security.security1 import Security1
    from rmaker_tools.common.transport.transport_http import Transport_HTTP
    from rmaker_tools.rmaker_local_ctrl.esp_rainmaker_ctrl import get_rainmaker_params, set_rainmaker_params

    def run():
        tp = Transport_HTTP(f"127.0.0.1:{server.port}")
        sec = Security1(POP, False)
        resp = None
        while True:
            req = sec.security_session(resp)
            if req is None:
                break
            resp = tp.send_data("esp_local_ctrl/session", req)
        loop = asyncio.new_event_loop()
        try:
            got = loop.run_until_complete(get_rainmaker_params(tp, sec))
            ok = loop.run_until_complete(set_rainmaker_params(tp, sec, {"Velaflame": {"Scale": 7}}))
        finally:
            loop.close()
        return got, ok

    got, ok = await asyncio.get_running_loop().run_in_executor(None, run)
    assert got["Velaflame"]["Name"] == "Test"
    assert ok
    assert fake.params["Velaflame"]["Scale"] == 7
