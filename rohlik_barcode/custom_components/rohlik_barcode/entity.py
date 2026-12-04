"""Base entity for Rohlík Barcode."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .manager import BarcodeManager


class RohlikBarcodeEntity(Entity):
    """An entity on the integration's single service device."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, manager: BarcodeManager, key: str) -> None:
        self.manager = manager
        entry_id = manager.entry.entry_id
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name="Rohlík Barcode",
            entry_type=DeviceEntryType.SERVICE,
        )
