"""Actions of Rohlík Barcode."""

from __future__ import annotations

from typing import TYPE_CHECKING

import voluptuous as vol

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN, MAX_QUANTITY, SOURCE_ACTION

if TYPE_CHECKING:
    from .manager import BarcodeManager

ATTR_BARCODE = "barcode"
ATTR_QUANTITY = "quantity"
ATTR_PRODUCT_ID = "product_id"
ATTR_ADD_TO_CART = "add_to_cart"

BARCODE_SCHEMA = vol.Schema({vol.Required(ATTR_BARCODE): cv.string})
PROCESS_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_BARCODE): cv.string,
        vol.Optional(ATTR_QUANTITY, default=1): vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_QUANTITY)),
    }
)
LINK_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_BARCODE): cv.string,
        vol.Required(ATTR_PRODUCT_ID): vol.All(vol.Coerce(int), vol.Range(min=1)),
        vol.Optional(ATTR_ADD_TO_CART, default=False): cv.boolean,
    }
)


def _manager(hass: HomeAssistant) -> BarcodeManager:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries or entries[0].state is not ConfigEntryState.LOADED:
        raise ServiceValidationError("Rohlík Barcode is not set up")
    return entries[0].runtime_data


def async_register_services(hass: HomeAssistant) -> None:
    """Register the integration's actions."""

    async def process_barcode(call: ServiceCall) -> None:
        manager = _manager(hass)
        manager.enqueue(call.data[ATTR_BARCODE], call.data[ATTR_QUANTITY], SOURCE_ACTION)

    async def link(call: ServiceCall) -> ServiceResponse:
        result = await _manager(hass).async_link(
            call.data[ATTR_BARCODE], call.data[ATTR_PRODUCT_ID], call.data[ATTR_ADD_TO_CART]
        )
        return result.as_event_data()

    async def block(call: ServiceCall) -> None:
        await _manager(hass).async_block(call.data[ATTR_BARCODE])

    async def unlink(call: ServiceCall) -> None:
        if not _manager(hass).unlink(call.data[ATTR_BARCODE]):
            raise ServiceValidationError("This barcode has no household mapping or block")

    hass.services.async_register(DOMAIN, "process_barcode", process_barcode, schema=PROCESS_SCHEMA)
    hass.services.async_register(
        DOMAIN, "link", link, schema=LINK_SCHEMA, supports_response=SupportsResponse.OPTIONAL
    )
    hass.services.async_register(DOMAIN, "block", block, schema=BARCODE_SCHEMA)
    hass.services.async_register(DOMAIN, "unlink", unlink, schema=BARCODE_SCHEMA)
