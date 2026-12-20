"""Velaflame inside a real (test) Home Assistant, against a fake candle.

Run from the repo root:
  pip install pytest-homeassistant-custom-component
  pip install --no-deps esp-rainmaker-cli && pip install protobuf
  python -m pytest tests/test_ha.py
"""

from __future__ import annotations

import copy
import json
import pathlib
from unittest.mock import AsyncMock, patch

import pytest
from aiohttp.test_utils import TestServer
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.velaflame.cloud import CloudAuthError
from custom_components.velaflame.const import DOMAIN
from fake_candle import FakeCandle

pytestmark = pytest.mark.usefixtures("socket_enabled")

POP = "1a2b3c4d"
NODE = "TESTNODE0000000000000"
CONFIG = json.loads((pathlib.Path(__file__).parent / "node_config.json").read_text())


def cloud_nodes(power=True):
    return [{
        "id": NODE, "node_id": NODE,
        "status": {"connectivity": {"connected": True}},
        "config": copy.deepcopy(CONFIG),
        "params": {
            "Local Control": {"POP": POP, "Type": 1},
            "Velaflame": {"Name": "VF1", "Power": power, "Hue": 15, "Saturation": 63, "Intensity": 12,
                          "Light Animation Mode": "Flicker", "Wick Animation Mode": "Natural",
                          "Speed": 37, "Scale": 58, "Fermata": 50, "Hue Split": 0},
        },
    }]


@pytest.fixture(autouse=True)
def card_js():
    """Skip HA's real mDNS and frontend in tests; yields the card-URL mock."""
    with patch("homeassistant.components.zeroconf.async_setup", AsyncMock(return_value=True)), \
         patch("homeassistant.components.frontend.async_setup", AsyncMock(return_value=True)), \
         patch("custom_components.velaflame.add_extra_js_url") as js:
        yield js


@pytest.fixture
async def candle():
    fake = FakeCandle(POP)
    fake.params["Velaflame"]["Name"] = "VF1"
    server = TestServer(fake.app(), host="127.0.0.1")
    await server.start_server()
    yield fake, server
    await server.close()


@pytest.fixture
def cloud():
    with patch("custom_components.velaflame.cloud.VelaflameCloud.async_login", AsyncMock()) as login, \
         patch("custom_components.velaflame.cloud.VelaflameCloud.async_get_nodes",
               AsyncMock(return_value=cloud_nodes())) as nodes, \
         patch("custom_components.velaflame.cloud.VelaflameCloud.async_set_params", AsyncMock()) as setp, \
         patch("custom_components.velaflame.coordinator.VelaflameCoordinator.async_start_discovery", AsyncMock()):
        yield {"login": login, "nodes": nodes, "set": setp}


async def test_config_flow(hass: HomeAssistant, cloud) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"email": "Me@Example.com", "password": "pw"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["nodes"][NODE]["pop"] == POP
    assert result["data"]["email"] == "me@example.com"
    await hass.async_block_till_done()


async def test_config_flow_bad_password(hass: HomeAssistant, cloud) -> None:
    cloud["login"].side_effect = CloudAuthError("Incorrect user name or password")
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"email": "me@example.com", "password": "bad"})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


def _entry(hass, options=None):
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="me@example.com",
        data={"email": "me@example.com", "password": "pw", "refresh_token": "r",
              "nodes": {NODE: {"name": "VF1", "pop": POP, "config": CONFIG}}},
        options=options or {},
    )
    entry.add_to_hass(hass)
    return entry


async def test_local_control(hass: HomeAssistant, cloud, candle, card_js) -> None:
    fake, server = candle
    entry = _entry(hass, {"hosts": {NODE: f"127.0.0.1:{server.port}"}})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    light = hass.states.get("light.vf1")
    assert light is not None and light.state == "on"
    assert light.attributes["effect"] == "Flicker"
    assert "Breathing" in light.attributes["effect_list"]
    assert hass.states.get("sensor.vf1_connection").state == "local"
    assert hass.states.get("select.vf1_wick_animation").state == "Natural"
    assert float(hass.states.get("number.vf1_animation_speed").state) == 37

    await hass.services.async_call("light", "turn_on",
        {"entity_id": "light.vf1", "hs_color": [200, 80], "brightness": 255, "effect": "Breathing"}, blocking=True)
    assert fake.sets[-1] == {"Velaflame": {"Power": True, "Intensity": 100, "Hue": 200,
                                           "Saturation": 80, "Light Animation Mode": "Breathing"}}
    await hass.services.async_call("light", "turn_off", {"entity_id": "light.vf1"}, blocking=True)
    assert fake.params["Velaflame"]["Power"] is False
    assert hass.states.get("light.vf1").state == "off"

    await hass.services.async_call("select", "select_option",
        {"entity_id": "select.vf1_wick_animation", "option": "Lively"}, blocking=True)
    await hass.services.async_call("number", "set_value",
        {"entity_id": "number.vf1_animation_speed", "value": 90}, blocking=True)
    assert fake.params["Velaflame"]["Wick Animation Mode"] == "Lively"
    assert fake.params["Velaflame"]["Speed"] == 90
    cloud["set"].assert_not_called()  # all writes went over the LAN

    # The dashboard card is served and loaded on every dashboard.
    card_js.assert_called_once()
    assert "/velaflame_static/velaflame-card.js" in card_js.call_args[0][1]

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_cloud_fallback(hass: HomeAssistant, cloud) -> None:
    entry = _entry(hass)  # no LAN address known
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.vf1_connection").state == "cloud"
    await hass.services.async_call("light", "turn_off", {"entity_id": "light.vf1"}, blocking=True)
    cloud["set"].assert_awaited_once_with(NODE, {"Velaflame": {"Power": False}})


async def test_local_only_without_lan(hass: HomeAssistant, cloud) -> None:
    entry = _entry(hass, {"local_only": True})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("light.vf1").state == "unavailable"
