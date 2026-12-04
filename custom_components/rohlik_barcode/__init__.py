"""Rohlík Barcode: add scanned products to a Rohlík Group cart."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv, issue_registry as ir
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, ISSUE_ACCOUNT_MISSING
from .database import BarcodeDatabase, load_builtin
from .manager import BarcodeManager
from .names import ProductNames
from .openfoodfacts import OpenFoodFacts
from .rohlik import RohlikAccount
from .services import async_register_services

PLATFORMS = [Platform.BUTTON, Platform.EVENT, Platform.SENSOR, Platform.SWITCH]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type RohlikBarcodeConfigEntry = ConfigEntry[BarcodeManager]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions."""
    async_register_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: RohlikBarcodeConfigEntry) -> bool:
    """Set up from a config entry. Never waits for the Rohlík account."""
    # One database for the domain, kept across reloads, so work still finishing
    # in an unloading entry and the reloaded entry share the same data.
    if (database := hass.data.get(DOMAIN)) is None:
        builtin = await hass.async_add_executor_job(load_builtin)
        database = BarcodeDatabase(hass, builtin)
        await database.async_load()
        hass.data[DOMAIN] = database

    manager = BarcodeManager(
        hass,
        entry,
        database,
        RohlikAccount(hass, entry),
        OpenFoodFacts(hass),
        ProductNames(hass, entry, database),
    )
    entry.runtime_data = manager
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Options are read on use, so changing them needs no reload.
    await manager.async_start()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: RohlikBarcodeConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.database.async_flush()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: RohlikBarcodeConfigEntry) -> None:
    """Delete the repair issue and the pending scans; keep what the household taught."""
    ir.async_delete_issue(hass, DOMAIN, ISSUE_ACCOUNT_MISSING)
    if (database := hass.data.pop(DOMAIN, None)) is None:
        database = BarcodeDatabase(hass, {})
        await database.async_load()
    await database.async_drop_pending()
