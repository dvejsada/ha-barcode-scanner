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
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    CONF_DEVICES,
    CONF_GITHUB_TOKEN,
    CONF_NOTIFY,
    CONF_OPEN_FOOD_FACTS,
    CONF_ROHLIK_ENTRY_ID,
    CONF_ROHLIK_UNIQUE_ID,
    CONF_SHARE_AUTOMATICALLY,
    CONF_UPDATE_LIST,
    DOMAIN,
    ROHLIK_DOMAIN,
)
from .github import GitHubError, async_check_token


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
        vol.Required(CONF_UPDATE_LIST, default=True): BooleanSelector(),
        vol.Optional(CONF_GITHUB_TOKEN): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        ),
        vol.Required(CONF_SHARE_AUTOMATICALLY, default=False): BooleanSelector(),
    }


async def _async_clean_options(
    hass: HomeAssistant, user_input: dict[str, Any], current_token: str | None
) -> tuple[dict[str, Any], dict[str, str]]:
    """The options to store, and the form's errors.

    A new GitHub token is tried against the repository before it is stored.
    """
    options = {CONF_DEVICES: [], CONF_NOTIFY: [], **user_input}
    token = (options.pop(CONF_GITHUB_TOKEN, None) or "").strip()
    errors: dict[str, str] = {}
    if options.get(CONF_SHARE_AUTOMATICALLY) and not token:
        errors[CONF_SHARE_AUTOMATICALLY] = "token_required"
    elif token and token != current_token:
        try:
            await async_check_token(hass, token)
        except GitHubError as err:
            errors[CONF_GITHUB_TOKEN] = "invalid_token" if err.auth else "cannot_connect"
    if token:
        options[CONF_GITHUB_TOKEN] = token
    return options, errors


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
            options, errors = await _async_clean_options(
                self.hass,
                {k: v for k, v in user_input.items() if k != CONF_ROHLIK_ENTRY_ID},
                None,
            )
            if account is None or account.domain != ROHLIK_DOMAIN:
                errors[CONF_ROHLIK_ENTRY_ID] = "account_not_found"
            elif not errors:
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
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(vol.Schema(schema), user_input or {}),
            errors=errors,
        )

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
    """Change scanners, notifications, lookups and sharing."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show the options."""
        errors: dict[str, str] = {}
        if user_input is not None:
            options, errors = await _async_clean_options(
                self.hass, user_input, self.config_entry.options.get(CONF_GITHUB_TOKEN)
            )
            if not errors:
                return self.async_create_entry(data=options)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(_options_schema(self.hass)),
                user_input if user_input is not None else self.config_entry.options,
            ),
            errors=errors,
        )
