"""The Scan event entity."""

from __future__ import annotations

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import RohlikBarcodeConfigEntry
from .const import RESULTS
from .entity import RohlikBarcodeEntity
from .manager import SIGNAL_RESULT, ScanResult


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RohlikBarcodeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the Scan event entity."""
    async_add_entities([ScanEventEntity(entry.runtime_data, "scan")])


class ScanEventEntity(RohlikBarcodeEntity, EventEntity):
    """Fires once per scan or teaching result, with the result as event type."""

    _attr_event_types = RESULTS

    async def async_added_to_hass(self) -> None:
        """Listen for results."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_RESULT, self._on_result)
        )

    @callback
    def _on_result(self, result: ScanResult) -> None:
        data = result.as_event_data()
        event_type = data.pop("result")
        self._trigger_event(event_type, data)
        self.async_write_ha_state()
