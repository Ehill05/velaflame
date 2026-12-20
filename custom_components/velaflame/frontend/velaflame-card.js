/*
 * Velaflame card: control one candle, or several at once.
 *
 *   type: custom:velaflame-card
 *   title: Living room          # optional
 *   entities:                   # optional; default = every Velaflame candle
 *     - light.vf1
 *     - light.candle_1
 *
 *   presets:                    # optional, added to the built-in ones
 *     - name: Fireside
 *       hue: 18
 *       saturation: 90
 *       brightness: 70          # percent
 *       effect: Flicker         # light animation
 *       wick: Lively
 *       speed: 60               # also scale, fermata, hue_split
 *   builtin_presets: false      # hide the built-in presets
 *
 * At a glance: power, brightness and a row of presets. Colour and Flicker
 * open from one-line summaries, one at a time. With several candles, tap
 * the "All N candles" line to choose which ones the controls change. Sliders send their value when you let go. Presets you save from
 * the card are kept in your Home Assistant user profile, so they follow you
 * across devices.
 */

const VERSION = "0.2.1";
const USER_DATA_KEY = "velaflame_presets";
const SWATCHES = [
  ["Candle", 22, 85], ["Amber", 32, 95], ["Soft white", 35, 25], ["Red", 2, 95],
  ["Pink", 330, 60], ["Purple", 280, 80], ["Blue", 220, 85], ["Green", 125, 80],
];
// Close to the app's built-in candle presets (the app doesn't publish exact values).
const BUILTIN_PRESETS = [
  { name: "Natural", hue: 22, saturation: 85, effect: "Flicker", wick: "Natural" },
  { name: "Ambient", hue: 30, saturation: 60, brightness: 45, effect: "Flicker", wick: "Calm" },
  { name: "Blue", hue: 220, saturation: 85, effect: "Flicker", wick: "Natural" },
  { name: "Green", hue: 125, saturation: 80, effect: "Flicker", wick: "Natural" },
  { name: "Purple", hue: 280, saturation: 80, effect: "Flicker", wick: "Natural" },
];
const WICK_KEY = "wick_animation";
const SLIDERS = [
  ["speed", "Speed"],
  ["scale", "Scale"],
  ["fermata", "Pause"],
  ["hue_split", "Hue split"],
];

const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

class VelaflameCard extends HTMLElement {
  static getStubConfig() {
    return {};
  }

  setConfig(config) {
    if (config.entities && !Array.isArray(config.entities)) {
      throw new Error("entities must be a list of light entities");
    }
    this._config = config || {};
    this._selected = null; // Set of entity ids, chosen on first render
    this._busy = {};
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    this._built = false;
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  getCardSize() {
    return this._candles().length > 1 ? 7 : 6;
  }

  // ---- data ------------------------------------------------------------

  _candles() {
    const hass = this._hass;
    if (!hass) return [];
    let ids = this._config.entities;
    if (!ids || !ids.length) {
      ids = Object.values(hass.entities || {})
        .filter((e) => e.platform === "velaflame" && e.entity_id.startsWith("light."))
        .map((e) => e.entity_id)
        .sort();
    }
    return ids
      .map((id) => (typeof id === "string" ? id : id.entity))
      .filter((id) => hass.states[id])
      .map((id) => {
        const st = hass.states[id];
        const reg = (hass.entities || {})[id] || {};
        const siblings = {};
        if (reg.device_id) {
          for (const e of Object.values(hass.entities || {})) {
            if (e.device_id === reg.device_id && e.platform === "velaflame" && e.translation_key) {
              siblings[e.translation_key] = e.entity_id;
            }
          }
        }
        return {
          id,
          name: st.attributes.friendly_name || id,
          state: st,
          on: st.state === "on",
          available: st.state !== "unavailable",
          siblings,
        };
      });
  }

  _active(candles) {
    if (!this._selected) this._selected = new Set(candles.map((c) => c.id));
    const chosen = candles.filter((c) => this._selected.has(c.id));
    return chosen.length ? chosen : candles;
  }

  // Shared value across the chosen candles, or null if they differ.
  _common(list, fn) {
    const vals = list.map(fn).filter((v) => v !== undefined && v !== null);
    if (!vals.length) return null;
    return vals.every((v) => JSON.stringify(v) === JSON.stringify(vals[0])) ? vals[0] : null;
  }

  _sibling(c, key) {
    const id = c.siblings[key];
    return id ? this._hass.states[id] : undefined;
  }

  // ---- actions ---------------------------------------------------------

  _call(domain, service, data) {
    return this._hass.callService(domain, service, data).catch((err) => {
      this._toast(err && err.message ? err.message : "Couldn't reach the candle");
    });
  }

  _lights(list) {
    return list.filter((c) => c.available).map((c) => c.id);
  }

  _setPower(list, on) {
    const ids = this._lights(list);
    if (ids.length) this._call("light", on ? "turn_on" : "turn_off", { entity_id: ids });
  }

  _setLight(list, data) {
    const ids = this._lights(list);
    return ids.length ? this._call("light", "turn_on", { entity_id: ids, ...data }) : Promise.resolve();
  }

  _setSibling(list, key, service, data) {
    const ids = list.filter((c) => c.available && c.siblings[key]).map((c) => c.siblings[key]);
    if (ids.length) this._call(key === WICK_KEY ? "select" : "number", service, { entity_id: ids, ...data });
  }

  _toast(message) {
    this.dispatchEvent(new CustomEvent("hass-notification", { detail: { message }, bubbles: true, composed: true }));
  }

  // ---- presets ---------------------------------------------------------

  async _loadPresets() {
    if (this._presetsLoaded || !this._hass) return;
    this._presetsLoaded = true;
    try {
      const res = await this._hass.callWS({ type: "frontend/get_user_data", key: USER_DATA_KEY });
      this._saved = Array.isArray(res && res.value) ? res.value : [];
    } catch (e) {
      this._saved = [];
    }
    this._render();
  }

  async _storePresets() {
    try {
      await this._hass.callWS({ type: "frontend/set_user_data", key: USER_DATA_KEY, value: this._saved });
    } catch (e) {
      this._toast("Couldn't save presets");
    }
  }

  _presets() {
    const out = [];
    if (this._config.builtin_presets !== false) out.push(...BUILTIN_PRESETS.map((p) => ({ ...p, kind: "builtin" })));
    for (const p of this._config.presets || []) out.push({ ...p, kind: "config" });
    for (const p of this._saved || []) out.push({ ...p, kind: "saved" });
    return out;
  }

  _snapshot(c) {
    const a = c.state.attributes;
    const p = {};
    if (a.hs_color) [p.hue, p.saturation] = a.hs_color.map(Math.round);
    if (a.brightness != null) p.brightness = Math.round((a.brightness * 100) / 255);
    if (a.effect) p.effect = a.effect;
    const w = this._sibling(c, WICK_KEY);
    if (w && w.state !== "unavailable") p.wick = w.state;
    for (const [k] of SLIDERS) {
      const n = this._sibling(c, k);
      if (n && !isNaN(parseFloat(n.state))) p[k] = Math.round(parseFloat(n.state));
    }
    return p;
  }

  _matches(c, p) {
    const a = c.state.attributes;
    if (!a.hs_color || p.hue == null) return false;
    const dh = Math.abs(((a.hs_color[0] - p.hue + 540) % 360) - 180);
    if (dh > 3 || Math.abs(a.hs_color[1] - (p.saturation ?? a.hs_color[1])) > 3) return false;
    if (p.effect && a.effect !== p.effect) return false;
    if (p.wick && this._sibling(c, WICK_KEY)?.state !== p.wick) return false;
    return true;
  }

  async _applyPreset(list, p) {
    const live = list.filter((c) => c.available);
    if (!live.length) return;
    const data = {};
    if (p.hue != null) data.hs_color = [Number(p.hue), Number(p.saturation ?? 100)];
    if (p.brightness != null) data.brightness_pct = Number(p.brightness);
    if (p.effect) data.effect = p.effect;
    await this._setLight(live, data);
    if (p.wick) this._setSibling(live, WICK_KEY, "select_option", { option: p.wick });
    for (const [k] of SLIDERS) if (p[k] != null) this._setSibling(live, k, "set_value", { value: Number(p[k]) });
  }

  // ---- rendering -------------------------------------------------------

  _flame(state, size) {
    const a = state.attributes || {};
    const on = state.state === "on";
    const [h, s] = a.hs_color || [30, 80];
    const b = on ? Math.max(0.35, (a.brightness || 128) / 255) : 0;
    const col = on ? `hsl(${h} ${Math.max(s, 8)}% ${60 + (100 - s) * 0.25}%)` : "var(--vf-off)";
    const anim = on && a.effect && a.effect !== "None" ? "flick" : "";
    return `<span class="flame ${anim}" style="--fc:${col};--fb:${b};width:${size}px;height:${Math.round(size * 1.35)}px"></span>`;
  }

  _dot(h, s) {
    return `hsl(${h} ${s}% ${55 + (100 - s) * 0.3}%)`;
  }

  _slider(key, label, value, min, max, extra = "") {
    const mixed = value === null;
    const v = mixed ? Math.round((min + max) / 2) : value;
    return `
      <label class="row ${extra}">
        <span class="lbl">${esc(label)}</span>
        <input type="range" data-k="${key}" min="${min}" max="${max}" step="1" value="${v}" class="${mixed ? "mixed" : ""}">
        <span class="val" data-v="${key}">${mixed ? "mixed" : v}</span>
      </label>`;
  }

  _seg(attr, options, current) {
    return `<div class="seg">${options
      .map((o) => `<button data-${attr}="${esc(o)}" class="${o === current ? "sel" : ""}">${esc(o)}</button>`)
      .join("")}</div>`;
  }

  _render() {
    if (!this._hass || !this._config) return;
    this._loadPresets();
    const candles = this._candles();
    const root = this.shadowRoot;
    if (!candles.length) {
      root.innerHTML = `${this._style()}<ha-card><div class="empty">No Velaflame candles found. Add the Velaflame integration, or list light entities under <code>entities</code>.</div></ha-card>`;
      return;
    }
    // Don't redraw under a finger mid-drag or while typing a preset name.
    if (this._dragging || this._naming) return;

    const list = this._active(candles);
    const multi = candles.length > 1;
    const live = list.filter((c) => c.available);
    const anyOn = live.some((c) => c.on);
    const first = (live[0] || list[0]).state;
    const attr = (c) => c.state.attributes;

    const bri = this._common(live, (c) => (attr(c).brightness != null ? Math.round((attr(c).brightness * 100) / 255) : null));
    const hs = this._common(live, (c) => attr(c).hs_color && attr(c).hs_color.map(Math.round));
    const effect = this._common(live, (c) => attr(c).effect);
    const effects = attr(list[0]).effect_list || [];
    const wickState = this._sibling(list[0], WICK_KEY);
    const wick = this._common(live, (c) => this._sibling(c, WICK_KEY)?.state);
    const wickOptions = wickState ? wickState.attributes.options || [] : [];

    const title = this._config.title || (multi ? "Velaflame" : candles[0].name);
    const scope = multi
      ? list.length === candles.length
        ? `All ${candles.length} candles`
        : list.map((c) => esc(c.name)).join(", ")
      : candles[0].available
        ? candles[0].on ? "On" : "Off"
        : "Unavailable";

    const chips = multi
      ? `<div class="chips">
          <button class="chip ${list.length === candles.length ? "sel" : ""}" data-all>All</button>
          ${candles
            .map(
              (c) => `<button class="chip ${this._selected.has(c.id) ? "sel" : ""} ${c.available ? "" : "na"}" data-pick="${esc(c.id)}" title="${c.available ? "" : "Unavailable"}">
                ${this._flame(c.state, 12)}<span>${esc(c.name)}</span></button>`
            )
            .join("")}
        </div>`
      : "";

    const swatches = SWATCHES.map(([name, h, s]) => {
      const sel = hs && Math.abs(hs[0] - h) <= 2 && Math.abs(hs[1] - s) <= 2;
      return `<button class="sw ${sel ? "sel" : ""}" data-sw="${h},${s}" title="${esc(name)}" aria-label="${esc(name)}" style="--c:${this._dot(h, s)}"></button>`;
    }).join("");

    const presets = this._presets();
    const presetChips = presets
      .map((p, i) => {
        const on = live.length && live.every((c) => this._matches(c, p));
        const dot = p.hue != null ? this._dot(p.hue, p.saturation ?? 100) : "var(--vf-off)";
        const del = this._editing && p.kind === "saved" ? `<span class="x" data-del="${i}" aria-label="Delete">×</span>` : "";
        return `<button class="pre ${on ? "sel" : ""}" data-preset="${i}"><span class="pdot" style="--c:${dot}"></span>${esc(p.name)}${del}</button>`;
      })
      .join("");
    const hasSaved = (this._saved || []).length > 0;

    const fine = SLIDERS.filter(([k]) => list.some((c) => c.siblings[k]))
      .map(([k, label]) => {
        const st = this._sibling(list[0], k);
        const val = this._common(live, (c) => {
          const s = this._sibling(c, k);
          return s && !isNaN(parseFloat(s.state)) ? Math.round(parseFloat(s.state)) : null;
        });
        return this._slider(`n:${k}`, label, val, st?.attributes.min ?? 0, st?.attributes.max ?? 100);
      })
      .join("");

    const swName = hs ? (SWATCHES.find(([, h, sat]) => Math.abs(hs[0] - h) <= 2 && Math.abs(hs[1] - sat) <= 2) || [])[0] : null;
    const colourSummary = hs
      ? `<span class="pdot" style="--c:${this._dot(hs[0], hs[1])}"></span>${esc(swName || `Hue ${hs[0]}, ${hs[1]}%`)}`
      : "Mixed";
    const flickerSummary = [effect ?? "Mixed", wick ? `${wick} wick` : null].filter(Boolean).map(esc).join(" · ");
    const sect = (key, label, summary, body) => `
      <div class="acc ${this._open === key ? "open" : ""}">
        <button class="acc-h" data-open="${key}" aria-expanded="${this._open === key}">
          <span class="acc-l">${label}</span><span class="acc-s">${summary}</span><span class="chev"></span>
        </button>
        ${this._open === key ? `<div class="acc-b">${body}</div>` : ""}
      </div>`;

    root.innerHTML = `${this._style()}
      <ha-card>
        <div class="head">
          ${this._flame(first, 26)}
          <div class="ttl"><div class="name">${esc(title)}</div>
            ${multi
              ? `<button class="sub pick" data-open="candles" aria-expanded="${this._open === "candles"}">${scope}<span class="chev sm"></span></button>`
              : `<div class="sub">${scope}</div>`}
          </div>
          <button class="power ${anyOn ? "on" : ""}" data-power ${live.length ? "" : "disabled"}
            aria-label="${anyOn ? "Turn off" : "Turn on"}">${anyOn ? "On" : "Off"}</button>
        </div>
        ${multi && this._open === "candles" ? chips : ""}
        <div class="body ${live.length ? "" : "dim"}">
          ${this._slider("bri", "Brightness", bri, 1, 100)}
          <div class="pres">${presetChips}
            <button class="pre add" data-save aria-label="Save current as a preset">+</button>
            ${hasSaved ? `<button class="pre add" data-edit>${this._editing ? "Done" : "Edit"}</button>` : ""}
          </div>
          <div class="name-row hide"><input type="text" maxlength="24" placeholder="Name this preset" data-name>
            <button class="link" data-name-ok>Save</button><button class="link" data-name-cancel>Cancel</button></div>
          <div class="accs">
            ${sect("colour", "Colour", colourSummary, `
              <div class="sws">${swatches}</div>
              ${this._slider("hue", "Hue", hs ? hs[0] : null, 0, 360, "hue")}
              ${this._slider("sat", "Saturation", hs ? hs[1] : null, 0, 100, "sat")}`)}
            ${sect("flicker", "Flicker", flickerSummary, `
              ${effects.length ? `<div class="grp"><div class="lbl">Light animation</div>${this._seg("effect", effects, effect)}</div>` : ""}
              ${wickOptions.length ? `<div class="grp"><div class="lbl">Wick</div>${this._seg("wick", wickOptions, wick)}</div>` : ""}
              ${fine}`)}
          </div>
        </div>
      </ha-card>`;

    root.querySelector(".sat input")?.style.setProperty("--h", hs ? hs[0] : 30);
    this._bind(list);
  }

  _bind(list) {
    const root = this.shadowRoot;
    const candles = this._candles();
    const on = (sel, fn) => root.querySelectorAll(sel).forEach((el) => el.addEventListener("click", (ev) => fn(el, ev)));

    on("[data-power]", () => this._setPower(list, !list.filter((c) => c.available).some((c) => c.on)));
    on("[data-all]", () => {
      this._selected = new Set(candles.map((c) => c.id));
      this._render();
    });
    on("[data-pick]", (b) => {
      const id = b.dataset.pick;
      // From "all", a tap means "just this one"; after that, taps add/remove.
      if (this._selected.size === candles.length) this._selected = new Set([id]);
      else if (this._selected.has(id)) {
        this._selected.delete(id);
        if (!this._selected.size) this._selected = new Set(candles.map((c) => c.id));
      } else this._selected.add(id);
      this._render();
    });
    on("[data-sw]", (b) => {
      const [h, s] = b.dataset.sw.split(",").map(Number);
      this._setLight(list, { hs_color: [h, s] });
    });
    on("[data-effect]", (b) => this._setLight(list, { effect: b.dataset.effect }));
    on("[data-wick]", (b) => this._setSibling(list, WICK_KEY, "select_option", { option: b.dataset.wick }));
    on("[data-open]", (b) => {
      // One section open at a time keeps the card short.
      this._open = this._open === b.dataset.open ? null : b.dataset.open;
      this._render();
    });

    // Presets
    on("[data-preset]", (b, ev) => {
      const all = this._presets();
      if (ev.target.dataset.del !== undefined) {
        const p = all[Number(ev.target.dataset.del)];
        this._saved = (this._saved || []).filter((s) => s.name !== p.name);
        this._storePresets();
        if (!this._saved.length) this._editing = false;
        this._render();
        return;
      }
      if (this._editing) return;
      this._applyPreset(list, all[Number(b.dataset.preset)]);
    });
    on("[data-edit]", () => {
      this._editing = !this._editing;
      this._render();
    });
    const nameRow = root.querySelector(".name-row");
    const nameInput = root.querySelector("[data-name]");
    on("[data-save]", () => {
      this._naming = true;
      nameRow.classList.remove("hide");
      nameInput.focus();
    });
    const finish = (save) => {
      const name = nameInput.value.trim();
      this._naming = false;
      if (save && name) {
        const src = list.find((c) => c.available) || list[0];
        const preset = { name, ...this._snapshot(src) };
        this._saved = [...(this._saved || []).filter((p) => p.name !== name), preset];
        this._storePresets();
      }
      this._render();
    };
    on("[data-name-ok]", () => finish(true));
    on("[data-name-cancel]", () => finish(false));
    nameInput?.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") finish(true);
      if (ev.key === "Escape") finish(false);
    });

    // Sliders
    root.querySelectorAll("input[type=range]").forEach((inp) => {
      const out = root.querySelector(`[data-v="${CSS.escape(inp.dataset.k)}"]`);
      inp.addEventListener("pointerdown", () => (this._dragging = true));
      inp.addEventListener("input", () => {
        this._dragging = true;
        inp.classList.remove("mixed");
        if (out) out.textContent = inp.value;
        if (inp.dataset.k === "hue") root.querySelector(".sat input")?.style.setProperty("--h", inp.value);
      });
      inp.addEventListener("change", () => {
        this._dragging = false;
        const v = Number(inp.value);
        const k = inp.dataset.k;
        if (k === "bri") this._setLight(list, { brightness_pct: v });
        else if (k === "hue" || k === "sat") {
          const h = Number(root.querySelector('[data-k="hue"]').value);
          const s = Number(root.querySelector('[data-k="sat"]').value);
          this._setLight(list, { hs_color: [h, s] });
        } else if (k.startsWith("n:")) this._setSibling(list, k.slice(2), "set_value", { value: v });
      });
    });
  }

  _style() {
    return `<style>
      :host{--vf-off:var(--disabled-text-color,#9e9e9e);--vf-accent:var(--state-light-active-color,#ff9800);}
      ha-card{padding:16px;display:flex;flex-direction:column;gap:12px;}
      .empty{font-size:13px;color:var(--secondary-text-color);}
      .head{display:flex;align-items:center;gap:12px;}
      .ttl{flex:1;min-width:0;}
      .name{font-size:18px;font-weight:500;color:var(--primary-text-color);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}
      .sub{font-size:12px;color:var(--secondary-text-color);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}
      .power{border:0;border-radius:999px;padding:8px 16px;min-width:64px;font:inherit;font-size:14px;font-weight:600;cursor:pointer;
        background:var(--secondary-background-color,#eee);color:var(--secondary-text-color);}
      .power.on{background:var(--vf-accent);color:#fff;}
      .power:disabled{opacity:.5;cursor:default;}
      .chips{display:flex;flex-wrap:wrap;gap:8px;}
      .chip{display:inline-flex;align-items:center;gap:8px;border:1px solid var(--divider-color,#ddd);border-radius:999px;padding:4px 12px;
        background:none;color:var(--secondary-text-color);font:inherit;font-size:13px;cursor:pointer;}
      .chip.sel{border-color:var(--vf-accent);color:var(--primary-text-color);background:color-mix(in srgb,var(--vf-accent) 12%,transparent);}
      .chip.na{opacity:.5;}
      .body{display:flex;flex-direction:column;gap:12px;}
      .body.dim{opacity:.5;pointer-events:none;}
      .row{display:grid;grid-template-columns:88px 1fr 44px;align-items:center;gap:12px;}
      .lbl{font-size:12px;color:var(--secondary-text-color);}
      .val{font-size:13px;text-align:right;color:var(--primary-text-color);font-variant-numeric:tabular-nums;}
      input[type=range]{width:100%;margin:0;accent-color:var(--vf-accent);height:24px;}
      input.mixed{opacity:.55;}
      .hue input,.sat input{appearance:none;-webkit-appearance:none;height:8px;border-radius:999px;}
      .hue input{background:linear-gradient(90deg,hsl(0 90% 55%),hsl(60 90% 55%),hsl(120 90% 45%),hsl(180 90% 45%),hsl(240 90% 60%),hsl(300 90% 55%),hsl(360 90% 55%));}
      .sat input{--h:30;background:linear-gradient(90deg,hsl(var(--h) 0% 85%),hsl(var(--h) 100% 50%));}
      .hue input::-webkit-slider-thumb,.sat input::-webkit-slider-thumb{-webkit-appearance:none;width:20px;height:20px;border-radius:50%;background:#fff;border:2px solid rgba(0,0,0,.25);box-shadow:0 1px 3px rgba(0,0,0,.3);}
      .hue input::-moz-range-thumb,.sat input::-moz-range-thumb{width:18px;height:18px;border-radius:50%;background:#fff;border:2px solid rgba(0,0,0,.25);}
      .sws{display:grid;grid-template-columns:repeat(8,minmax(0,32px));gap:8px;justify-content:space-between;}
      .sw{width:100%;aspect-ratio:1;border-radius:50%;border:2px solid transparent;background:var(--c);cursor:pointer;padding:0;
        box-shadow:inset 0 0 0 1px rgba(0,0,0,.12);}
      .sw.sel{border-color:var(--primary-text-color);}
      .pre{display:inline-flex;align-items:center;gap:8px;border:1px solid var(--divider-color,#ddd);border-radius:999px;padding:4px 12px;
        background:none;color:var(--primary-text-color);font:inherit;font-size:13px;cursor:pointer;}
      .pre.sel{border-color:var(--vf-accent);background:color-mix(in srgb,var(--vf-accent) 12%,transparent);}
      .pre.add{border-style:dashed;color:var(--secondary-text-color);}
      .pdot{width:12px;height:12px;border-radius:50%;background:var(--c);box-shadow:0 0 6px var(--c);}
      .x{margin-left:4px;font-size:16px;line-height:1;color:var(--error-color,#db4437);}
      .name-row{display:flex;gap:8px;align-items:center;}
      .name-row input{flex:1;min-width:0;font:inherit;font-size:13px;padding:8px 12px;border-radius:8px;border:1px solid var(--divider-color,#ccc);
        background:var(--card-background-color,#fff);color:var(--primary-text-color);}
      .link{align-self:flex-start;border:0;background:none;color:var(--primary-color);font:inherit;font-size:13px;padding:4px 0;cursor:pointer;}
      .grp{display:flex;flex-direction:column;gap:8px;}
      .pick{display:inline-flex;align-items:center;gap:4px;border:0;background:none;padding:0;font:inherit;font-size:12px;cursor:pointer;max-width:100%;}
      .pres{display:flex;gap:8px;overflow-x:auto;scrollbar-width:none;padding-bottom:2px;
        mask-image:linear-gradient(90deg,#000 calc(100% - 24px),transparent);-webkit-mask-image:linear-gradient(90deg,#000 calc(100% - 24px),transparent);}
      .pres::-webkit-scrollbar{display:none;}
      .pre{flex:none;}
      .accs{display:flex;flex-direction:column;border-top:1px solid var(--divider-color,#e0e0e0);}
      .acc{border-bottom:1px solid var(--divider-color,#e0e0e0);}
      .acc-h{width:100%;display:flex;align-items:center;gap:12px;border:0;background:none;padding:12px 0;font:inherit;cursor:pointer;color:var(--primary-text-color);text-align:left;}
      .acc-l{font-size:14px;font-weight:500;width:72px;flex:none;}
      .acc-s{flex:1;min-width:0;display:inline-flex;align-items:center;gap:8px;font-size:13px;color:var(--secondary-text-color);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}
      .chev{flex:none;width:8px;height:8px;border-right:2px solid var(--secondary-text-color);border-bottom:2px solid var(--secondary-text-color);transform:rotate(45deg);margin:0 4px 4px;transition:transform .15s;}
      .chev.sm{width:6px;height:6px;margin:0 4px 3px;}
      [aria-expanded="true"] .chev,[aria-expanded="true"].pick .chev{transform:rotate(225deg);margin-bottom:-2px;}
      .acc-b{display:flex;flex-direction:column;gap:12px;padding:0 0 16px;}
      .seg{display:flex;flex-wrap:wrap;gap:4px;}
      .seg button{border:1px solid var(--divider-color,#ddd);border-radius:8px;padding:4px 12px;background:none;color:var(--primary-text-color);font:inherit;font-size:13px;cursor:pointer;}
      .seg button.sel{background:var(--vf-accent);border-color:var(--vf-accent);color:#fff;}
      .extra{display:flex;flex-direction:column;gap:12px;}
      .hide{display:none;}
      .flame{flex:none;display:inline-block;border-radius:50% 50% 50% 50% / 60% 60% 40% 40%;
        background:radial-gradient(ellipse at 50% 70%,#fff 0 18%,var(--fc) 45%,transparent 72%);
        opacity:calc(.25 + var(--fb) * .75);filter:drop-shadow(0 0 calc(var(--fb) * 6px) var(--fc));}
      .flame.flick{animation:flick 1.6s infinite ease-in-out;}
      @keyframes flick{0%,100%{transform:scale(1,1)}30%{transform:scale(.96,1.04)}60%{transform:scale(1.03,.97)}}
      @media (prefers-reduced-motion:reduce){.flame.flick{animation:none;}}
    </style>`;
  }
}

customElements.define("velaflame-card", VelaflameCard);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "velaflame-card",
  name: "Velaflame",
  description: "Control one Velaflame candle, or several at once.",
  preview: true,
});
console.info(`%c VELAFLAME-CARD %c ${VERSION} `, "background:#ff9800;color:#fff", "");
