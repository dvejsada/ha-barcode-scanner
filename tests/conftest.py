"""Fixtures: a fake HA-RohlikCZ account, fake actions and a fake phone."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import pytest

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError

from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.rohlik_barcode.const import (
    BUILTIN_URL,
    CONF_DEVICES,
    CONF_NOTIFY,
    CONF_OPEN_FOOD_FACTS,
    CONF_ROHLIK_ENTRY_ID,
    CONF_ROHLIK_UNIQUE_ID,
    CONF_UPDATE_LIST,
    DOMAIN,
    RESULT_EVENT,
)

BUTTER_EAN = "8595643813046"  # built-in: cz 1462148 "Miil Máslo 82%"
BUTTER_ID = 1462148
UNKNOWN_EAN = "4006381333931"  # valid check digit, not in the database


BUTTER_NAME = "Miil Máslo 82%"


@pytest.fixture(autouse=True)
def shop_product_pages(aioclient_mock: AiohttpClientMocker) -> AiohttpClientMocker:
    """The shop's public product pages: butter is known; other IDs are 404."""
    aioclient_mock.get(
        f"https://www.rohlik.cz/api/v1/products/{BUTTER_ID}",
        json={"id": BUTTER_ID, "name": BUTTER_NAME, "archived": False},
    )
    # The built-in list on GitHub: unchanged, unless a test registers another answer first.
    aioclient_mock.get(BUILTIN_URL, status=304)
    return aioclient_mock


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load the integration from custom_components."""


@dataclass
class FakeRohlik:
    """Records calls to the fake HA-RohlikCZ actions and decides their answers."""

    entry: MockConfigEntry
    added: list[tuple[int, int]] = field(default_factory=list)
    searches: list[dict[str, Any]] = field(default_factory=list)
    refuse: bool = False
    fail: bool = False
    search_results: Callable[[str, bool], list[dict[str, Any]]] = lambda query, favourite: []


@pytest.fixture
async def rohlik(hass: HomeAssistant) -> FakeRohlik:
    """A loaded HA-RohlikCZ account (shop cz) with fake actions."""
    entry = MockConfigEntry(domain="rohlikcz", title="Rohlík", data={"site": "cz"}, unique_id="42")
    entry.add_to_hass(hass)
    entry.mock_state(hass, ConfigEntryState.LOADED)
    fake = FakeRohlik(entry)

    async def add_to_cart(call: ServiceCall) -> dict[str, Any]:
        if fake.fail:
            raise HomeAssistantError("shop offline")
        fake.added.append((call.data["product_id"], call.data["quantity"]))
        return {"added_products": [] if fake.refuse else [call.data["product_id"]]}

    async def search_product(call: ServiceCall) -> dict[str, Any]:
        fake.searches.append(dict(call.data))
        return {"search_results": fake.search_results(call.data["product_name"], call.data["favourite"])}

    hass.services.async_register(
        "rohlikcz", "add_to_cart", add_to_cart, supports_response=SupportsResponse.ONLY
    )
    hass.services.async_register(
        "rohlikcz", "search_product", search_product, supports_response=SupportsResponse.ONLY
    )
    return fake


@pytest.fixture
def phone(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Notifications sent to notify.mobile_app_phone (a Companion app)."""
    sent: list[dict[str, Any]] = []

    async def notify(call: ServiceCall) -> None:
        sent.append(dict(call.data))

    hass.services.async_register("notify", "mobile_app_phone", notify)
    return sent


@pytest.fixture
def results(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Result events fired by the integration."""
    fired: list[dict[str, Any]] = []
    hass.bus.async_listen(RESULT_EVENT, lambda event: fired.append(dict(event.data)))
    return fired


@pytest.fixture
def options() -> dict[str, Any]:
    """Options of the integration's entry; tests may change them before setup."""
    return {
        CONF_OPEN_FOOD_FACTS: False,
        CONF_DEVICES: [],
        CONF_NOTIFY: ["mobile_app_phone"],
        # No download from GitHub unless a test mocks it.
        CONF_UPDATE_LIST: False,
    }


@pytest.fixture
async def setup(
    hass: HomeAssistant, rohlik: FakeRohlik, phone: list, results: list, options: dict[str, Any]
) -> MockConfigEntry:
    """Set up Rohlík Barcode linked to the fake account."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_ROHLIK_ENTRY_ID: rohlik.entry.entry_id, CONF_ROHLIK_UNIQUE_ID: "42"},
        options=options,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def scan(hass: HomeAssistant, barcode: str, device_id: str | None = "scanner") -> None:
    """Fire the ESPHome scanner event and wait for processing."""
    hass.bus.async_fire("esphome.barcode_scanned", {"barcode": barcode, "device_id": device_id})
    await hass.async_block_till_done()
