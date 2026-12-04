"""Scanning known products, failures, pausing and blocking."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.rohlik_barcode.const import (
    CONF_DEVICES,
    CONF_ROHLIK_ENTRY_ID,
    DOMAIN,
    ISSUE_ACCOUNT_MISSING,
)

from .conftest import BUTTER_EAN, BUTTER_ID, FakeRohlik, scan


async def test_known_product_is_added(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, results: list
) -> None:
    """A built-in product is added, and the result names it."""
    await scan(hass, BUTTER_EAN)
    assert rohlik.added == [(BUTTER_ID, 1)]
    assert results[-1] | {} == {
        "result": "added", "barcode": BUTTER_EAN, "source": "scan", "ean": BUTTER_EAN,
        "shop": "cz", "product_id": BUTTER_ID, "product_name": "Miil Máslo 82%",
        "quantity": 1, "reason": None,
    }
    state = hass.states.get("event.rohlik_barcode_scan")
    assert state.attributes["event_type"] == "added"
    assert state.attributes["product_id"] == BUTTER_ID


async def test_repeated_scans_add_each_time(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik
) -> None:
    """Scanning the same product twice adds it twice, in order."""
    await scan(hass, BUTTER_EAN)
    await scan(hass, BUTTER_EAN)
    assert rohlik.added == [(BUTTER_ID, 1), (BUTTER_ID, 1)]


async def test_refused_product(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, results: list
) -> None:
    """A product missing from added_products is reported as refused."""
    rohlik.refuse = True
    await scan(hass, BUTTER_EAN)
    assert (results[-1]["result"], results[-1]["reason"]) == ("add_failed", "refused")


async def test_action_error(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, results: list
) -> None:
    """An error raised by HA-RohlikCZ becomes add_failed/error, not an exception."""
    rohlik.fail = True
    await scan(hass, BUTTER_EAN)
    assert (results[-1]["result"], results[-1]["reason"]) == ("add_failed", "error")


async def test_account_not_loaded(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, results: list
) -> None:
    """While the account is reloading, scans fail with account_unavailable."""
    rohlik.entry.mock_state(hass, ConfigEntryState.SETUP_RETRY)
    await scan(hass, BUTTER_EAN)
    assert rohlik.added == []
    assert (results[-1]["result"], results[-1]["reason"]) == ("add_failed", "account_unavailable")


async def test_actions_not_registered(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, results: list
) -> None:
    """If HA-RohlikCZ's actions don't exist (yet), scans fail cleanly."""
    hass.services.async_remove("rohlikcz", "add_to_cart")
    await scan(hass, BUTTER_EAN)
    assert (results[-1]["result"], results[-1]["reason"]) == ("add_failed", "account_unavailable")


async def test_account_removed_and_readded(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, results: list
) -> None:
    """A removed account raises a repair issue; re-adding it re-links by unique ID."""
    await hass.config_entries.async_remove(rohlik.entry.entry_id)
    await scan(hass, BUTTER_EAN)
    assert (results[-1]["result"], results[-1]["reason"]) == ("add_failed", "account_unavailable")
    assert ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_ACCOUNT_MISSING)

    readded = MockConfigEntry(domain="rohlikcz", data={"site": "cz"}, unique_id="42")
    readded.add_to_hass(hass)
    readded.mock_state(hass, ConfigEntryState.LOADED)
    await scan(hass, BUTTER_EAN)
    assert results[-1]["result"] == "added"
    assert setup.data[CONF_ROHLIK_ENTRY_ID] == readded.entry_id
    assert ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_ACCOUNT_MISSING) is None


async def test_shop_is_read_on_every_scan(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, results: list
) -> None:
    """After the account moves to another shop, Czech mappings no longer apply."""
    hass.config_entries.async_update_entry(rohlik.entry, data={"site": "de"})
    await scan(hass, BUTTER_EAN)
    assert rohlik.added == []
    assert (results[-1]["result"], results[-1]["shop"]) == ("unknown", "de")


async def test_paused(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, results: list
) -> None:
    """With Add to cart off, known products are reported but not added."""
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.rohlik_barcode_add_to_cart"}, blocking=True
    )
    await scan(hass, BUTTER_EAN)
    assert rohlik.added == []
    assert results[-1]["result"] == "paused"


async def test_block_overrides_builtin(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, results: list
) -> None:
    """A household block hides a built-in mapping; unlink restores it."""
    await hass.services.async_call(DOMAIN, "block", {"barcode": BUTTER_EAN}, blocking=True)
    await scan(hass, BUTTER_EAN)
    assert results[-1]["result"] == "ignored"
    await hass.services.async_call(DOMAIN, "unlink", {"barcode": BUTTER_EAN}, blocking=True)
    await scan(hass, BUTTER_EAN)
    assert results[-1]["result"] == "added"


async def test_invalid_and_unsupported(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, results: list
) -> None:
    """Non-barcodes and in-store codes are reported and never added."""
    await scan(hass, "hello")
    await scan(hass, "2900001012348")
    assert [r["result"] for r in results] == ["invalid", "unsupported"]
    assert rohlik.added == []


async def test_process_barcode_action(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, results: list
) -> None:
    """The action feeds the same pipeline, with a quantity."""
    await hass.services.async_call(
        DOMAIN, "process_barcode", {"barcode": BUTTER_EAN, "quantity": 3}, blocking=True
    )
    await hass.async_block_till_done()
    assert rohlik.added == [(BUTTER_ID, 3)]
    assert results[-1]["source"] == "action"


async def test_device_filter(
    hass: HomeAssistant, rohlik: FakeRohlik, options: dict, results: list, phone: list
) -> None:
    """With scanners chosen, events from other devices are ignored."""
    options[CONF_DEVICES] = ["kitchen"]
    entry = MockConfigEntry(
        domain=DOMAIN, data={CONF_ROHLIK_ENTRY_ID: rohlik.entry.entry_id}, options=options
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await scan(hass, BUTTER_EAN, device_id="garage")
    assert results == []
    await scan(hass, BUTTER_EAN, device_id="kitchen")
    assert rohlik.added == [(BUTTER_ID, 1)]


async def test_link_action(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, results: list
) -> None:
    """link maps a barcode to a product ID; later scans add it."""
    response = await hass.services.async_call(
        DOMAIN, "link", {"barcode": "4006381333931", "product_id": 777},
        blocking=True, return_response=True,
    )
    assert response["result"] == "linked"
    await scan(hass, "4006381333931")
    assert rohlik.added == [(777, 1)]
