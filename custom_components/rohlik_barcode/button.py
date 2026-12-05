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
    """Share products the household taught: send the issue, or prepare a link to it."""

    async def async_press(self) -> None:
        """With a GitHub token, create the issue; without one, show the pre-filled link."""
        await self.manager.async_share_button()
