"""Config and options flows."""

from __future__ import annotations

from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.rohlik_barcode.const import (
    CONF_DEVICES,
    CONF_NOTIFY,
    CONF_OPEN_FOOD_FACTS,
    CONF_ROHLIK_ENTRY_ID,
    CONF_ROHLIK_UNIQUE_ID,
    CONF_SHARE_AUTOMATICALLY,
    CONF_UPDATE_LIST,
    DOMAIN,
)

from .conftest import FakeRohlik


async def test_aborts_without_rohlik_account(hass: HomeAssistant) -> None:
    """HA-RohlikCZ must be set up first."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_rohlik_account"


async def test_create_entry(hass: HomeAssistant, rohlik: FakeRohlik, phone: list) -> None:
    """The account is stored as data, the rest as options."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_ROHLIK_ENTRY_ID: rohlik.entry.entry_id,
            CONF_OPEN_FOOD_FACTS: False,
            CONF_NOTIFY: ["mobile_app_phone"],
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {
        CONF_ROHLIK_ENTRY_ID: rohlik.entry.entry_id, CONF_ROHLIK_UNIQUE_ID: "42",
    }
    assert result["options"] == {
        CONF_OPEN_FOOD_FACTS: False,
        CONF_DEVICES: [],
        CONF_NOTIFY: ["mobile_app_phone"],
        CONF_UPDATE_LIST: True,
        CONF_SHARE_AUTOMATICALLY: False,
    }
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert entry.state is ConfigEntryState.LOADED

    # Only one entry is allowed.
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"


async def test_options_flow(hass: HomeAssistant, setup: MockConfigEntry) -> None:
    """Options change without a reload."""
    result = await hass.config_entries.options.async_init(setup.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {CONF_OPEN_FOOD_FACTS: True, CONF_DEVICES: ["dev1"], CONF_NOTIFY: ["phone", "family"]},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert setup.options[CONF_NOTIFY] == ["phone", "family"]
