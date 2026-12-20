"""Config flow: sign in with the Velaflame app account."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .cloud import CloudAuthError, CloudError, VelaflameCloud
from .const import (
    CONF_EMAIL, CONF_HOSTS, CONF_LOCAL_ONLY, CONF_NODES, CONF_PASSWORD, CONF_REFRESH_TOKEN, DOMAIN,
)
from .coordinator import nodes_from_cloud

LOGIN_SCHEMA = vol.Schema({vol.Required(CONF_EMAIL): str, vol.Required(CONF_PASSWORD): str})


class VelaflameConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def _login(self, email: str, password: str) -> tuple[dict[str, Any] | None, str | None]:
        cloud = VelaflameCloud(async_get_clientsession(self.hass), email, password)
        try:
            await cloud.async_login()
            nodes = nodes_from_cloud(await cloud.async_get_nodes())
        except CloudAuthError:
            return None, "invalid_auth"
        except CloudError:
            return None, "cannot_connect"
        if not nodes:
            return None, "no_candles"
        return {
            CONF_EMAIL: email,
            CONF_PASSWORD: password,
            CONF_REFRESH_TOKEN: cloud.refresh_token,
            CONF_NODES: nodes,
        }, None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            email = user_input[CONF_EMAIL].strip().lower()
            await self.async_set_unique_id(email)
            self._abort_if_unique_id_configured()
            data, error = await self._login(email, user_input[CONF_PASSWORD])
            if data:
                return self.async_create_entry(title=f"Velaflame ({len(data[CONF_NODES])} candles)", data=data)
            errors["base"] = error or "unknown"
        return self.async_show_form(step_id="user", data_schema=LOGIN_SCHEMA, errors=errors)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data, error = await self._login(entry.data[CONF_EMAIL], user_input[CONF_PASSWORD])
            if data:
                return self.async_update_reload_and_abort(entry, data=data)
            errors["base"] = error or "unknown"
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): str}),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return VelaflameOptionsFlow()


class VelaflameOptionsFlow(OptionsFlow):
    """Local-only switch, and fixed LAN addresses for when mDNS can't see a candle."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        nodes: dict[str, dict[str, Any]] = self.config_entry.data.get(CONF_NODES, {})
        hosts = dict(self.config_entry.options.get(CONF_HOSTS) or {})
        # HA shows untranslated field keys as-is, so key each field by the
        # candle's name (plus a short id in case two share a name).
        fields = {f"{info.get('name', nid)} address ({nid[:6]})": nid for nid, info in nodes.items()}
        if user_input is not None:
            new_hosts = {
                nid: user_input[key].strip()
                for key, nid in fields.items()
                if (user_input.get(key) or "").strip()
            }
            return self.async_create_entry(
                data={CONF_LOCAL_ONLY: user_input[CONF_LOCAL_ONLY], CONF_HOSTS: new_hosts}
            )
        schema: dict[Any, Any] = {
            vol.Required(CONF_LOCAL_ONLY, default=self.config_entry.options.get(CONF_LOCAL_ONLY, False)): bool,
        }
        for key, nid in fields.items():
            schema[vol.Optional(key, description={"suggested_value": hosts.get(nid, "")})] = str
        return self.async_show_form(step_id="init", data_schema=vol.Schema(schema))
