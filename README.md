# Velaflame for Home Assistant

A **local-first** Home Assistant integration for Velaflame smart candles.
It signs in to your Velaflame account once to find your candles, then talks to
each candle directly on your network. If a candle can't be reached locally, it
falls back to the Velaflame cloud (you can turn that off).

> **Not affiliated with Velaflame.** This is an independent, community-built
> project. "Velaflame" is used only to describe compatibility. Use it with your
> own candles and account. Developed with Claude; tested against a simulated
> candle, not yet on every real one.

## Install via HACS (custom repository)

1. In Home Assistant: **HACS → ⋮ → Custom repositories**, add this repository's
   URL with category **Integration**.
2. Download **Velaflame** in HACS and **restart Home Assistant**.
3. **Settings → Devices & services → Add integration → Velaflame**, and sign in
   with the email and password you use in the Velaflame app.

Manual install: copy `custom_components/velaflame` into your HA `config/custom_components/` folder and restart.

## What you get, per candle

| Entity | What it does |
| --- | --- |
| Light | On/off, colour (hue + saturation), brightness (the candle's Intensity), and **effect** = light animation (Flicker, Color Wheel, Breathing, …) |
| Wick animation (select) | Off, Calm, Natural, Lively |
| Animation speed, Animation scale, Pause factor, Hue split (numbers) | The app's animation sliders |
| Connection (diagnostic) | `Local`, `Cloud` or `Offline`: how HA reached the candle on the last update |

## Dashboard card

The integration ships a **Velaflame card** and loads it on every dashboard for
you (no separate install). Add it from the card picker, or in YAML:

```yaml
type: custom:velaflame-card
title: Living room          # optional
entities:                   # optional; default is every Velaflame candle
  - light.vf1
  - light.candle_1
presets:                    # optional, added to the built-in ones
  - name: Fireside
    hue: 18
    saturation: 90
    brightness: 70          # percent
    effect: Flicker         # light animation
    wick: Lively
    speed: 60               # also scale, fermata, hue_split
builtin_presets: false      # hide the built-in presets
```

At a glance it shows power, brightness and a row of **presets**; everything
else is folded away behind one-line summaries, one open at a time:

- **Colour** (shows the current colour): quick swatches, hue and saturation.
- **Flicker** (shows the current animation and wick): light animation, wick
  animation, and speed, scale, pause and hue split.

Presets apply colour, brightness and flicker in one tap. The built-in Natural,
Ambient, Blue, Green and Purple are close to the app's presets, not exact
copies. **+** saves the candle's current look under a name, in your Home
Assistant user profile, so it follows you across devices; **Edit** removes saved ones.

With several candles, tap the "All N candles" line under the title to pick
which ones the controls change. Sliders send when you let go.

State refreshes every 10 seconds over the LAN (the cloud is read at most every 30 seconds).

## How it works

Velaflame candles are ESP32-C3s running Espressif's **ESP RainMaker** with
*Local Control* enabled. At setup the integration reads each candle's config
and its local-control key (PoP) from Velaflame's RainMaker cloud. After that it
finds candles by mDNS (`_esp_local_ctrl._tcp`) and talks to them on port 8080
using Espressif's local-control protocol (X25519 + AES-CTR, "security 1").

The candle only keeps one local session at a time. If the phone app takes it
over, the integration quietly reconnects on its next call.

## Options

**Settings → Devices & services → Velaflame → Configure**

- **Never use the cloud**: candles that aren't reachable on your network show
  as unavailable instead of going through the cloud. Setup still needs the cloud once.
- **Candle addresses**: if a candle's Connection shows *Cloud* while it's on your
  Wi-Fi (mDNS often doesn't cross VLANs), give it a fixed IP in your router and
  type it here.

## Not included (yet)

Schedules, scenes and presets from the app; Wi-Fi reset; firmware updates.
None of these are written to the candle by this integration.

## Tests

```
pip install pytest-homeassistant-custom-component
pip install --no-deps esp-rainmaker-cli && pip install protobuf
PYTHONPATH=.:tests python -m pytest -o asyncio_mode=auto tests/test_ha.py
PYTHONPATH=tests python -m pytest -o asyncio_mode=auto tests/test_local_ctrl.py
```

`tests/fake_candle.py` is a simulated candle built from Espressif's own
protobuf definitions; `test_local_ctrl.py` also runs Espressif's own
esp-rainmaker-cli client against it, as a reference for the wire format.
