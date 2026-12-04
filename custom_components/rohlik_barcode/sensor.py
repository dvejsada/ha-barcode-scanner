"""The Pending products sensor."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import RohlikBarcodeConfigEntry
from .const import SIGNAL_UPDATE
from .entity import RohlikBarcodeEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RohlikBarcodeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the Pending products sensor."""
    async_add_entities([PendingSensor(entry.runtime_data, "pending")])


class PendingSensor(RohlikBarcodeEntity, SensorEntity):
    """Number of unknown products waiting to be taught; details in attributes."""

    _unrecorded_attributes = frozenset({"pending"})

    async def async_added_to_hass(self) -> None:
        """Update when pending scans change."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_UPDATE, self.async_write_ha_state)
        )

    @property
    def native_value(self) -> int:
        """Return the number of pending scans."""
        return len(self.manager.database.pending)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """List the pending scans with their candidates."""
        return {
            "pending": [
                {
                    "barcode": item["ean"],
                    "shop": item["shop"],
                    "quantity": item["quantity"],
                    "scanned_at": item["scanned_at"],
                    "hint": item.get("hint"),
                    "candidates": item.get("candidates", []),
                }
                for item in self.manager.database.pending.values()
            ]
        }
