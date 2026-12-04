"""Regression tests for review findings: races, stale taps and silent failures."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
import pytest
import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse

from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.rohlik_barcode.const import (
    CONF_NOTIFY,
    CONF_OPEN_FOOD_FACTS,
    CONF_ROHLIK_ENTRY_ID,
    CONF_ROHLIK_UNIQUE_ID,
    DOMAIN,
    STORAGE_KEY,
)

from .conftest import BUTTER_EAN, UNKNOWN_EAN, FakeRohlik, scan

A = {"id": 111, "name": "A", "amount": "", "price": ""}
B = {"id": 222, "name": "B", "amount": "", "price": ""}
C = {"id": 333, "name": "C", "amount": "", "price": ""}
OFF_URL = f"https://world.openfoodfacts.org/api/v2/product/{UNKNOWN_EAN}.json"
PENDING = "sensor.rohlik_barcode_pending_products"


def _pid(sent: list[dict[str, Any]]) -> str:
    tagged = next(p for p in reversed(sent) if "tag" in p.get("data", {}))
    return tagged["data"]["tag"].removeprefix("rohlik_barcode_")


async def _tap(hass: HomeAssistant, action: str, **extra: Any) -> None:
    hass.bus.async_fire("mobile_app_notification_action", {"action": action, **extra})
    await hass.async_block_till_done()


@pytest.fixture
def slow_phone(hass: HomeAssistant) -> dict[str, Any]:
    """notify.mobile_app_slow, which can be made to hang until a gate opens."""
    state: dict[str, Any] = {"gate": None, "sent": []}

    async def notify(call: ServiceCall) -> None:
        state["sent"].append(dict(call.data))
        if state["gate"] is not None:
            await state["gate"].wait()

    hass.services.async_register("notify", "mobile_app_slow", notify)
    return state


async def _setup(hass: HomeAssistant, rohlik: FakeRohlik, **options: Any) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_ROHLIK_ENTRY_ID: rohlik.entry.entry_id, CONF_ROHLIK_UNIQUE_ID: "42"},
        options={CONF_OPEN_FOOD_FACTS: False, "devices": [], CONF_NOTIFY: ["mobile_app_slow"]}
        | options,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _yield(times: int = 10) -> None:
    for _ in range(times):
        await asyncio.sleep(0)


async def test_rescan_during_resolve_is_added(
    hass: HomeAssistant, rohlik: FakeRohlik, slow_phone: dict, results: list
) -> None:
    """A scan while a tap is still being handled sees the new mapping."""
    rohlik.search_results = lambda q, f: [A, B]
    await _setup(hass, rohlik)
    await scan(hass, UNKNOWN_EAN)
    pid = _pid(slow_phone["sent"])
    await _tap(hass, f"RHB_{pid}_S", reply_text="a")
    slow_phone["gate"] = asyncio.Event()
    hass.bus.async_fire("mobile_app_notification_action", {"action": f"RHB_{pid}_111"})
    await _yield(1)
    hass.bus.async_fire("esphome.barcode_scanned", {"barcode": UNKNOWN_EAN})
    await _yield(5)
    slow_phone["gate"].set()
    slow_phone["gate"] = None
    await hass.async_block_till_done()
    assert hass.states.get(PENDING).state == "0"
    assert rohlik.added == [(111, 1), (111, 1)]


async def test_tap_on_outdated_list_is_ignored(
    hass: HomeAssistant, rohlik: FakeRohlik, slow_phone: dict, results: list
) -> None:
    """A tap on a product the current list no longer offers adds nothing (not another product)."""
    rohlik.search_results = lambda q, f: [A, B] if q == "a" else [C]
    await _setup(hass, rohlik)
    await scan(hass, UNKNOWN_EAN)
    pid = _pid(slow_phone["sent"])
    await _tap(hass, f"RHB_{pid}_S", reply_text="a")  # phones show 1=A 2=B
    slow_phone["gate"] = asyncio.Event()  # the next update is slow to arrive
    hass.bus.async_fire("mobile_app_notification_action", {"action": f"RHB_{pid}_S", "reply_text": "c"})
    await _yield()
    hass.bus.async_fire("mobile_app_notification_action", {"action": f"RHB_{pid}_111"})  # A
    await _yield(5)
    slow_phone["gate"].set()
    slow_phone["gate"] = None
    await hass.async_block_till_done()
    assert rohlik.added == []
    assert hass.states.get(PENDING).state == "1"
    await _tap(hass, f"RHB_{pid}_333")
    assert rohlik.added == [(333, 1)]


async def test_quantity_restarts_after_add_window(
    hass: HomeAssistant, rohlik: FakeRohlik, slow_phone: dict, freezer: FrozenDateTimeFactory
) -> None:
    """Scans hours apart don't add up: the earlier one may be in an ordered cart."""
    rohlik.search_results = lambda q, f: [A]
    await _setup(hass, rohlik)
    await scan(hass, UNKNOWN_EAN)
    freezer.tick(timedelta(hours=20))
    await scan(hass, UNKNOWN_EAN)
    pid = _pid(slow_phone["sent"])
    await _tap(hass, f"RHB_{pid}_S", reply_text="a")
    await _tap(hass, f"RHB_{pid}_111")
    assert rohlik.added == [(111, 1)]


async def test_quantity_is_capped(
    hass: HomeAssistant, rohlik: FakeRohlik, slow_phone: dict
) -> None:
    """Merged quantities stop at 99."""
    await _setup(hass, rohlik)
    for _ in range(3):
        await hass.services.async_call(
            DOMAIN, "process_barcode", {"barcode": UNKNOWN_EAN, "quantity": 99}, blocking=True
        )
    await hass.async_block_till_done()
    assert hass.states.get(PENDING).attributes["pending"][0]["quantity"] == 99


async def test_paused_scan_then_unpaused_tap_is_not_added(
    hass: HomeAssistant, rohlik: FakeRohlik, slow_phone: dict
) -> None:
    """Pause is judged when the product was scanned."""
    rohlik.search_results = lambda q, f: [A]
    await _setup(hass, rohlik)
    switch = {"entity_id": "switch.rohlik_barcode_add_to_cart"}
    await hass.services.async_call("switch", "turn_off", switch, blocking=True)
    await scan(hass, UNKNOWN_EAN)
    await hass.services.async_call("switch", "turn_on", switch, blocking=True)
    pid = _pid(slow_phone["sent"])
    await _tap(hass, f"RHB_{pid}_S", reply_text="a")
    await _tap(hass, f"RHB_{pid}_111")
    assert rohlik.added == []


async def test_pause_survives_reload(
    hass: HomeAssistant, rohlik: FakeRohlik, slow_phone: dict, results: list
) -> None:
    """The switch state is kept with the household data."""
    entry = await _setup(hass, rohlik)
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.rohlik_barcode_add_to_cart"}, blocking=True
    )
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("switch.rohlik_barcode_add_to_cart").state == "off"
    await scan(hass, BUTTER_EAN)
    assert results[-1]["result"] == "paused"


async def test_unexpected_open_food_facts_response_still_notifies(
    hass: HomeAssistant, rohlik: FakeRohlik, slow_phone: dict,
    aioclient_mock: AiohttpClientMocker, results: list,
) -> None:
    """A malformed Open Food Facts answer still leads to a notification."""
    await _setup(hass, rohlik, **{CONF_OPEN_FOOD_FACTS: True})
    aioclient_mock.get(OFF_URL, json=["rate limited"])
    await scan(hass, UNKNOWN_EAN)
    assert results[-1]["result"] == "unknown"
    assert [a["title"] for a in slow_phone["sent"][-1]["data"]["actions"]] == ["Search"]


async def test_reload_during_resolve_keeps_link(
    hass: HomeAssistant, rohlik: FakeRohlik, slow_phone: dict, results: list
) -> None:
    """A reload while a tap is being handled doesn't lose the mapping."""
    rohlik.search_results = lambda q, f: [A]
    entry = await _setup(hass, rohlik)
    await scan(hass, UNKNOWN_EAN)
    pid = _pid(slow_phone["sent"])
    await _tap(hass, f"RHB_{pid}_S", reply_text="a")
    slow_phone["gate"] = asyncio.Event()
    hass.bus.async_fire("mobile_app_notification_action", {"action": f"RHB_{pid}_111"})
    await _yield(1)
    reload = hass.async_create_task(hass.config_entries.async_reload(entry.entry_id))
    await asyncio.sleep(0.2)
    slow_phone["gate"].set()
    slow_phone["gate"] = None
    await reload
    await hass.async_block_till_done()
    await scan(hass, UNKNOWN_EAN)
    assert results[-1]["result"] == "added"


async def test_failed_search_keeps_candidates(
    hass: HomeAssistant, rohlik: FakeRohlik, slow_phone: dict
) -> None:
    """A search that fails keeps the earlier candidates and says it failed."""
    rohlik.search_results = lambda q, f: [A, B]
    await _setup(hass, rohlik)
    await scan(hass, UNKNOWN_EAN)
    pid = _pid(slow_phone["sent"])
    await _tap(hass, f"RHB_{pid}_S", reply_text="a")
    hass.services.async_remove("rohlikcz", "search_product")
    await _tap(hass, f"RHB_{pid}_S", reply_text="b")
    last = slow_phone["sent"][-1]
    assert [a["title"] for a in last["data"]["actions"]] == ["1", "2", "Search"]
    assert "The search failed" in last["message"]


async def test_schema_mismatch_is_reported(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, results: list
) -> None:
    """An HA-RohlikCZ whose schema rejects the call gives add_failed/error, not silence."""
    hass.services.async_remove("rohlikcz", "add_to_cart")

    async def add(call: ServiceCall) -> dict[str, Any]:
        return {"added_products": [call.data["product_id"]]}

    hass.services.async_register(
        "rohlikcz", "add_to_cart", add,
        schema=vol.Schema({vol.Required("product_id"): int, vol.Required("quantity"): int}),
        supports_response=SupportsResponse.ONLY,
    )
    await scan(hass, BUTTER_EAN)
    assert (results[-1]["result"], results[-1]["reason"]) == ("add_failed", "error")


async def test_other_notify_targets_get_no_clear_command(
    hass: HomeAssistant, rohlik: FakeRohlik, slow_phone: dict
) -> None:
    """Only Companion app targets receive clear_notification."""
    family: list[dict[str, Any]] = []

    async def notify(call: ServiceCall) -> None:
        family.append(dict(call.data))

    hass.services.async_register("notify", "family", notify)
    await _setup(hass, rohlik, **{CONF_NOTIFY: ["mobile_app_slow", "family"]})
    await scan(hass, UNKNOWN_EAN)
    await hass.services.async_call(DOMAIN, "block", {"barcode": UNKNOWN_EAN}, blocking=True)
    assert slow_phone["sent"][-1]["message"] == "clear_notification"
    assert all(m["message"] != "clear_notification" for m in family)
    assert family  # it did get the question


async def test_private_qr_content_is_not_passed_on(
    hass: HomeAssistant, setup: MockConfigEntry, results: list
) -> None:
    """A non-product code (e.g. a Wi-Fi QR code) is reported without its content."""
    await scan(hass, "WIFI:T:WPA;S:home;P:secret-password;;")
    assert results[-1]["result"] == "invalid"
    assert "secret" not in str(results[-1])
    assert "secret" not in str(hass.states.get("event.rohlik_barcode_scan").attributes)


async def test_restart_during_first_search_resumes(
    hass: HomeAssistant, hass_storage: dict[str, Any], rohlik: FakeRohlik, slow_phone: dict
) -> None:
    """A pending scan stored before its first search finished is searched again on start."""
    hass_storage[STORAGE_KEY] = {
        "version": 1,
        "key": STORAGE_KEY,
        "data": {
            "mappings": {},
            "blocked": {},
            "adding_enabled": True,
            "pending": {
                "0123456789abcdef": {
                    "shop": "cz", "ean": UNKNOWN_EAN, "quantity": 1,
                    "scanned_at": "2099-01-01T00:00:00+00:00", "adding": True,
                    "searched": False, "hint": None, "candidates": [],
                }
            },
        },
    }
    await _setup(hass, rohlik)
    assert slow_phone["sent"][-1]["data"]["tag"] == "rohlik_barcode_0123456789abcdef"


async def test_account_not_loaded_still_reads_shop(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, results: list
) -> None:
    """While the account is reloading, blocked barcodes are still ignored."""
    from homeassistant.config_entries import ConfigEntryState

    await hass.services.async_call(DOMAIN, "block", {"barcode": BUTTER_EAN}, blocking=True)
    rohlik.entry.mock_state(hass, ConfigEntryState.SETUP_RETRY)
    await scan(hass, BUTTER_EAN)
    assert results[-1]["result"] == "ignored"
