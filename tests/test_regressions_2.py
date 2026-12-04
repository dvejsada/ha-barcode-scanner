"""Regression tests for the second review round."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util

from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.rohlik_barcode import rohlik as rohlik_module
from custom_components.rohlik_barcode.const import (
    CONF_OPEN_FOOD_FACTS,
    CONF_ROHLIK_ENTRY_ID,
    CONF_ROHLIK_UNIQUE_ID,
    DOMAIN,
    STORAGE_KEY,
)

from .conftest import BUTTER_EAN, BUTTER_ID, UNKNOWN_EAN, FakeRohlik, scan

A = {"id": 111, "name": "A", "amount": "", "price": ""}
OFF_URL = f"https://world.openfoodfacts.org/api/v2/product/{UNKNOWN_EAN}.json"
PENDING = "sensor.rohlik_barcode_pending_products"


def _pid(sent: list[dict[str, Any]]) -> str:
    return sent[-1]["data"]["tag"].removeprefix("rohlik_barcode_")


async def _tap(hass: HomeAssistant, action: str, **extra: Any) -> None:
    hass.bus.async_fire("mobile_app_notification_action", {"action": action, **extra})
    await hass.async_block_till_done()


async def _setup(hass: HomeAssistant, rohlik: FakeRohlik, options: dict[str, Any]) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_ROHLIK_ENTRY_ID: rohlik.entry.entry_id, CONF_ROHLIK_UNIQUE_ID: "42"},
        options=options,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _slow_add(hass: HomeAssistant, gate: asyncio.Event | None, added: list[int]) -> None:
    """Replace add_to_cart: the product is added at once, the answer waits for the gate."""
    hass.services.async_remove("rohlikcz", "add_to_cart")

    async def add_to_cart(call: ServiceCall) -> dict[str, Any]:
        added.append(call.data["product_id"])
        if gate is not None:
            await gate.wait()
        return {"added_products": [call.data["product_id"]]}

    hass.services.async_register(
        "rohlikcz", "add_to_cart", add_to_cart, supports_response=SupportsResponse.ONLY
    )


async def test_remove_keeps_what_was_taught(
    hass: HomeAssistant, hass_storage: dict[str, Any], setup: MockConfigEntry,
    rohlik: FakeRohlik, phone: list, results: list, options: dict[str, Any],
) -> None:
    """Removing the integration drops pending scans but keeps mappings and blocks."""
    await hass.services.async_call(DOMAIN, "link", {"barcode": UNKNOWN_EAN, "product_id": 5}, blocking=True)
    await scan(hass, "4006381333948")  # another unknown product: a pending scan
    await hass.config_entries.async_remove(setup.entry_id)
    await hass.async_block_till_done()
    stored = hass_storage[STORAGE_KEY]["data"]
    assert stored["mappings"]["cz"][UNKNOWN_EAN]["id"] == 5
    assert stored["pending"] == {}

    await _setup(hass, rohlik, options)
    await scan(hass, UNKNOWN_EAN)
    assert results[-1]["result"] == "added"
    assert rohlik.added[-1] == (5, 1)


async def test_timeout_is_not_reported_as_a_plain_failure(
    hass: HomeAssistant, setup: MockConfigEntry, results: list, monkeypatch: pytest.MonkeyPatch
) -> None:
    """HA-RohlikCZ adds before it refreshes: a timeout says it may be in the cart."""
    monkeypatch.setattr(rohlik_module, "ADD_TIMEOUT", 0.05)
    added: list[int] = []
    gate = asyncio.Event()
    _slow_add(hass, gate, added)
    await scan(hass, BUTTER_EAN)
    gate.set()
    assert added == [BUTTER_ID]
    assert (results[-1]["result"], results[-1]["reason"]) == ("add_failed", "timeout")


async def test_timeout_on_tap_says_check_the_cart(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, phone: list,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The outcome notification after a timeout asks to check the cart."""
    rohlik.search_results = lambda q, f: [A]
    await scan(hass, UNKNOWN_EAN)
    pid = _pid(phone)
    await _tap(hass, f"RHB_{pid}_S", reply_text="a")
    monkeypatch.setattr(rohlik_module, "ADD_TIMEOUT", 0.05)
    gate = asyncio.Event()
    _slow_add(hass, gate, [])
    await _tap(hass, f"RHB_{pid}_111")
    gate.set()
    assert phone[-1]["title"] == "Remembered; adding it took too long, check the cart"


async def test_failed_first_search_says_so_and_is_retried(
    hass: HomeAssistant, rohlik: FakeRohlik, phone: list, options: dict[str, Any],
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """If every Rohlík search failed, the phone says so, and the next scan searches again."""
    aioclient_mock.get(OFF_URL, json={"status": 1, "product": {"product_name": "Pencil", "brands": "FC"}})
    await _setup(hass, rohlik, options | {CONF_OPEN_FOOD_FACTS: True})
    search = hass.services.async_services_for_domain("rohlikcz")["search_product"]
    hass.services.async_remove("rohlikcz", "search_product")
    await scan(hass, UNKNOWN_EAN)
    assert "The search failed" in phone[-1]["message"]
    assert "No match found" not in phone[-1]["message"]

    hass.services.async_register(
        "rohlikcz", "search_product", search.job.target, supports_response=SupportsResponse.ONLY
    )
    rohlik.search_results = lambda q, f: [A]
    await scan(hass, UNKNOWN_EAN)
    assert [a["title"] for a in phone[-1]["data"]["actions"]] == ["1", "Search"]


async def test_shop_change_drops_pending_scan(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, phone: list
) -> None:
    """A search after the account moved to another shop doesn't link that shop's product."""
    await scan(hass, UNKNOWN_EAN)
    pid = _pid(phone)
    hass.config_entries.async_update_entry(rohlik.entry, data={"site": "de"})
    rohlik.search_results = lambda q, f: [A]  # a Knuspr.de product
    await _tap(hass, f"RHB_{pid}_S", reply_text="a")
    await _tap(hass, f"RHB_{pid}_111")
    database = hass.data[DOMAIN]
    assert database.lookup("cz", UNKNOWN_EAN).product_id is None
    assert database.lookup("de", UNKNOWN_EAN).product_id is None
    assert hass.states.get(PENDING).state == "0"
    assert phone[-1]["message"] == "clear_notification"
    assert rohlik.searches == []


async def test_pending_scans_of_older_version_are_kept(
    hass: HomeAssistant, hass_storage: dict[str, Any], rohlik: FakeRohlik, phone: list,
    options: dict[str, Any],
) -> None:
    """Stored pending scans without the newer keys are not searched again."""
    hass_storage[STORAGE_KEY] = {
        "version": 1,
        "key": STORAGE_KEY,
        "data": {
            "mappings": {},
            "blocked": {},
            "pending": {
                "0a1b2c3d": {
                    "shop": "cz", "ean": UNKNOWN_EAN, "quantity": 1,
                    "scanned_at": dt_util.utcnow().isoformat(), "hint": "pencil", "candidates": [A],
                }
            },
        },
    }
    await _setup(hass, rohlik, options)
    item = hass.data[DOMAIN].pending["0a1b2c3d"]
    assert item["candidates"] == [A]
    assert item["searched"] is True
    assert item["adding"] is True
    assert phone == []
    await _tap(hass, "RHB_0a1b2c3d_111")
    assert rohlik.added == [(111, 1)]


async def test_pause_is_judged_when_the_scan_arrives(
    hass: HomeAssistant, setup: MockConfigEntry, results: list
) -> None:
    """A scan waiting behind a slow add uses the switch as it was when scanned."""
    added: list[int] = []
    gate = asyncio.Event()
    _slow_add(hass, gate, added)
    hass.bus.async_fire("esphome.barcode_scanned", {"barcode": BUTTER_EAN, "device_id": "s"})
    await asyncio.sleep(0)
    hass.bus.async_fire("esphome.barcode_scanned", {"barcode": BUTTER_EAN, "device_id": "s"})
    await asyncio.sleep(0)
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.rohlik_barcode_add_to_cart"}, blocking=True
    )
    gate.set()
    await hass.async_block_till_done()
    assert [r["result"] for r in results] == ["added", "added"]
    assert added == [BUTTER_ID, BUTTER_ID]


async def test_question_never_lands_after_its_outcome(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik
) -> None:
    """A question still being sent when the product is chosen doesn't come back."""
    sent: list[dict[str, Any]] = []
    gate = asyncio.Event()

    async def notify(call: ServiceCall) -> None:
        if "actions" in call.data.get("data", {}) and sent:
            await gate.wait()  # the rescan's question is slow to send
        sent.append(dict(call.data))

    hass.services.async_register("notify", "mobile_app_phone", notify)
    rohlik.search_results = lambda q, f: [A]
    await scan(hass, UNKNOWN_EAN)
    pid = _pid(sent)
    item = hass.data[DOMAIN].pending[pid]
    hass.data[DOMAIN].put_pending(pid, {**item, "candidates": [A]})
    hass.bus.async_fire("esphome.barcode_scanned", {"barcode": UNKNOWN_EAN, "device_id": "s"})
    for _ in range(10):
        await asyncio.sleep(0)
    hass.bus.async_fire("mobile_app_notification_action", {"action": f"RHB_{pid}_111"})
    for _ in range(10):
        await asyncio.sleep(0)
    gate.set()
    await hass.async_block_till_done()
    assert sent[-1]["title"] == "Added to the cart"
    assert "actions" not in sent[-1]["data"]


async def test_outcome_goes_only_to_the_companion_app(
    hass: HomeAssistant, rohlik: FakeRohlik, phone: list, options: dict[str, Any]
) -> None:
    """Other notify services get the question but no follow-up messages."""
    family: list[dict[str, Any]] = []

    async def notify(call: ServiceCall) -> None:
        family.append(dict(call.data))

    hass.services.async_register("notify", "family", notify)
    await _setup(hass, rohlik, options | {"notify": ["mobile_app_phone", "family"]})
    rohlik.search_results = lambda q, f: [A]
    await scan(hass, UNKNOWN_EAN)
    pid = _pid(phone)
    await _tap(hass, f"RHB_{pid}_S", reply_text="a")
    await _tap(hass, f"RHB_{pid}_111")
    assert phone[-1]["title"] == "Added to the cart"
    assert all("actions" in m["data"] for m in family)


async def test_reconfigure_links_another_account(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, results: list
) -> None:
    """Reconfigure switches the account and keeps the household's mappings."""
    await hass.services.async_call(DOMAIN, "link", {"barcode": UNKNOWN_EAN, "product_id": 5}, blocking=True)
    other = MockConfigEntry(domain="rohlikcz", title="Knuspr", data={"site": "de"}, unique_id="43")
    other.add_to_hass(hass)
    other.mock_state(hass, ConfigEntryState.LOADED)

    result = await setup.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ROHLIK_ENTRY_ID: other.entry_id}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert setup.data == {CONF_ROHLIK_ENTRY_ID: other.entry_id, CONF_ROHLIK_UNIQUE_ID: "43"}

    await scan(hass, UNKNOWN_EAN)  # linked for cz only
    assert (results[-1]["result"], results[-1]["shop"]) == ("unknown", "de")
    assert hass.data[DOMAIN].lookup("cz", UNKNOWN_EAN).product_id is not None
