"""Config and options flows for Rohlík Barcode."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.selector import (
    BooleanSelector,
    ConfigEntrySelector,
    ConfigEntrySelectorConfig,
    DeviceSelector,
    DeviceSelectorConfig,
    SelectSelector,
    SelectSelectorConfig,
)

from .const import (
    CONF_DEVICES,
    CONF_NOTIFY,
    CONF_OPEN_FOOD_FACTS,
    CONF_ROHLIK_ENTRY_ID,
    CONF_ROHLIK_UNIQUE_ID,
    DOMAIN,
    ROHLIK_DOMAIN,
)


def _options_schema(hass: HomeAssistant) -> dict[vol.Marker, Any]:
    """Options fields. Values are suggested, not defaulted, so a cleared field stays cleared."""
    notify_services = sorted(
        name for name in hass.services.async_services_for_domain("notify") if name != "send_message"
    )
    return {
        vol.Required(CONF_OPEN_FOOD_FACTS, default=True): BooleanSelector(),
        vol.Optional(CONF_DEVICES): DeviceSelector(
            DeviceSelectorConfig(integration="esphome", multiple=True)
        ),
        vol.Optional(CONF_NOTIFY): SelectSelector(
            SelectSelectorConfig(options=notify_services, multiple=True, custom_value=True)
        ),
    }


class RohlikBarcodeConfigFlow(ConfigFlow, domain=DOMAIN):
    """Link the integration to a Rohlík account."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose the account and the options."""
        accounts = self.hass.config_entries.async_entries(ROHLIK_DOMAIN)
        if not accounts:
            return self.async_abort(reason="no_rohlik_account")

        errors: dict[str, str] = {}
        if user_input is not None:
            account = self.hass.config_entries.async_get_entry(user_input[CONF_ROHLIK_ENTRY_ID])
            if account is None or account.domain != ROHLIK_DOMAIN:
                errors[CONF_ROHLIK_ENTRY_ID] = "account_not_found"
            else:
                options = {
                    CONF_DEVICES: [],
                    CONF_NOTIFY: [],
                    **{k: v for k, v in user_input.items() if k != CONF_ROHLIK_ENTRY_ID},
                }
                return self.async_create_entry(
                    title="Rohlík Barcode",
                    data={
                        CONF_ROHLIK_ENTRY_ID: account.entry_id,
                        CONF_ROHLIK_UNIQUE_ID: account.unique_id,
                    },
                    options=options,
                )

        schema = {
            vol.Required(
                CONF_ROHLIK_ENTRY_ID, default=accounts[0].entry_id
            ): ConfigEntrySelector(ConfigEntrySelectorConfig(integration=ROHLIK_DOMAIN)),
            **_options_schema(self.hass),
        }
        return self.async_show_form(step_id="user", data_schema=vol.Schema(schema), errors=errors)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Link another Rohlík account, keeping what the household taught."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            account = self.hass.config_entries.async_get_entry(user_input[CONF_ROHLIK_ENTRY_ID])
            if account is None or account.domain != ROHLIK_DOMAIN:
                errors[CONF_ROHLIK_ENTRY_ID] = "account_not_found"
            else:
                return self.async_update_reload_and_abort(
                    entry,
                    data_updates={
                        CONF_ROHLIK_ENTRY_ID: account.entry_id,
                        CONF_ROHLIK_UNIQUE_ID: account.unique_id,
                    },
                )

        accounts = self.hass.config_entries.async_entries(ROHLIK_DOMAIN)
        if not accounts:
            return self.async_abort(reason="no_rohlik_account")
        current = entry.data.get(CONF_ROHLIK_ENTRY_ID)
        default = current if any(a.entry_id == current for a in accounts) else accounts[0].entry_id
        schema = vol.Schema(
            {
                vol.Required(CONF_ROHLIK_ENTRY_ID, default=default): ConfigEntrySelector(
                    ConfigEntrySelectorConfig(integration=ROHLIK_DOMAIN)
                )
            }
        )
        return self.async_show_form(step_id="reconfigure", data_schema=schema, errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return RohlikBarcodeOptionsFlow()


class RohlikBarcodeOptionsFlow(OptionsFlow):
    """Change scanners, notifications and Open Food Facts lookups."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show the options."""
        if user_input is not None:
            return self.async_create_entry(data={CONF_DEVICES: [], CONF_NOTIFY: [], **user_input})
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(_options_schema(self.hass)), self.config_entry.options
            ),
        )
