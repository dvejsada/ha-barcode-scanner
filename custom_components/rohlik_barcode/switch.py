"""The Add to cart switch."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import RohlikBarcodeConfigEntry
from .entity import RohlikBarcodeEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RohlikBarcodeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the Add to cart switch."""
    async_add_entities([AddToCartSwitch(entry.runtime_data, "add_to_cart")])


class AddToCartSwitch(RohlikBarcodeEntity, SwitchEntity):
    """When off, known products are not added; teaching only links.

    The state is kept with the household data, so it survives restarts.
    """

    @property
    def is_on(self) -> bool:
        """Return whether scans add products to the cart."""
        return self.manager.adding_enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Add scanned products to the cart."""
        self.manager.adding_enabled = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Stop adding; unknown products can still be taught."""
        self.manager.adding_enabled = False
        self.async_write_ha_state()
