"""The Share taught products button."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import RohlikBarcodeConfigEntry
from .entity import RohlikBarcodeEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RohlikBarcodeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the Share taught products button."""
    async_add_entities([ShareButton(entry.runtime_data, "share")])


class ShareButton(RohlikBarcodeEntity, ButtonEntity):
    """Prepare a pre-filled GitHub issue with products the household taught."""

    async def async_press(self) -> None:
        """Show a notification with the link and what it shares."""
        self.manager.async_share_notification()
