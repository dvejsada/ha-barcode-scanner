"""Teaching unknown products through phone notifications."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
import pytest

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.rohlik_barcode.const import CONF_OPEN_FOOD_FACTS, DOMAIN

from .conftest import UNKNOWN_EAN, FakeRohlik, scan

PENCIL = {"id": 111, "name": "Faber-Castell tužka", "amount": "1 ks", "price": "19,90 Kč"}
PENCIL_SET = {"id": 222, "name": "Faber-Castell sada tužek", "amount": "6 ks", "price": "89,90 Kč"}
OFF_URL = f"https://world.openfoodfacts.org/api/v2/product/{UNKNOWN_EAN}.json"


@pytest.fixture
def candidates(rohlik: FakeRohlik) -> None:
    """Every search finds the two pencil products."""
    rohlik.search_results = lambda query, favourite: [] if favourite else [PENCIL, PENCIL_SET]


def _pending_id(phone: list[dict[str, Any]]) -> str:
    return phone[-1]["data"]["tag"].removeprefix("rohlik_barcode_")


async def _tap(hass: HomeAssistant, action: str, **extra: Any) -> None:
    hass.bus.async_fire("mobile_app_notification_action", {"action": action, **extra})
    await hass.async_block_till_done()


async def test_unknown_without_open_food_facts(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, phone: list, results: list
) -> None:
    """With no hint to search for, the notification offers only Search."""
    await scan(hass, UNKNOWN_EAN)
    assert results[-1]["result"] == "unknown"
    assert rohlik.searches == []
    notification = phone[-1]
    assert notification["title"] == "Unknown product"
    assert "No match found" in notification["message"]
    actions = notification["data"]["actions"]
    assert [a["title"] for a in actions] == ["Search"]
    assert actions[0]["behavior"] == "textInput"
    assert hass.states.get("sensor.rohlik_barcode_pending_products").state == "1"


async def test_search_reply_then_choice_adds(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, phone: list,
    results: list, candidates: None,
) -> None:
    """Typing a name finds candidates; choosing one links, adds and clears the notification."""
    await scan(hass, UNKNOWN_EAN)
    pending_id = _pending_id(phone)

    await _tap(hass, f"RHB_{pending_id}_S", reply_text="tužka")
    assert rohlik.searches[-1]["product_name"] == "tužka"
    message = phone[-1]["message"]
    assert "1. Faber-Castell tužka · 1 ks · 19,90 Kč" in message
    actions = phone[-1]["data"]["actions"]
    assert [a["title"] for a in actions] == ["1", "2", "Search"]
    assert actions[1]["action"] == f"RHB_{pending_id}_222"

    await _tap(hass, f"RHB_{pending_id}_222")
    assert rohlik.added == [(222, 1)]
    assert results[-1]["result"] == "added"
    assert results[-1]["source"] == "teaching"
    # The question is replaced by the outcome.
    assert phone[-1] == {
        "title": "Added to the cart",
        "message": "Faber-Castell sada tužek",
        "data": {"tag": f"rohlik_barcode_{pending_id}"},
    }
    assert hass.states.get("sensor.rohlik_barcode_pending_products").state == "0"

    # The household mapping is used from now on.
    await scan(hass, UNKNOWN_EAN)
    assert rohlik.added[-1] == (222, 1)
    assert results[-1]["product_name"] == "Faber-Castell sada tužek"


async def test_ios_text_input_key(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, phone: list, candidates: None
) -> None:
    """iOS reports the typed text as textInput."""
    await scan(hass, UNKNOWN_EAN)
    await _tap(hass, f"RHB_{_pending_id(phone)}_S", textInput="pencil")
    assert rohlik.searches[-1]["product_name"] == "pencil"


async def test_repeat_unknown_scan_merges_quantity(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, phone: list, candidates: None
) -> None:
    """Scanning the same unknown product again raises the quantity of one pending scan."""
    await scan(hass, UNKNOWN_EAN)
    await scan(hass, UNKNOWN_EAN)
    pending = hass.states.get("sensor.rohlik_barcode_pending_products")
    assert pending.state == "1"
    assert pending.attributes["pending"][0]["quantity"] == 2
    assert phone[-1]["title"] == "Unknown product (×2)"
    pending_id = _pending_id(phone)
    await _tap(hass, f"RHB_{pending_id}_S", reply_text="tužka")
    await _tap(hass, f"RHB_{pending_id}_111")
    assert rohlik.added == [(111, 2)]
    assert phone[-1]["message"] == "Faber-Castell tužka (×2)"


async def test_late_answer_links_without_adding(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, phone: list,
    results: list, candidates: None, freezer: FrozenDateTimeFactory,
) -> None:
    """A choice made long after the scan links the product but doesn't add it."""
    await scan(hass, UNKNOWN_EAN)
    pending_id = _pending_id(phone)
    await _tap(hass, f"RHB_{pending_id}_S", reply_text="tužka")
    freezer.tick(timedelta(hours=2))
    await _tap(hass, f"RHB_{pending_id}_111")
    assert rohlik.added == []
    assert results[-1]["result"] == "linked"
    assert phone[-1]["title"] == "Remembered, not added to the cart"


async def test_paused_choice_links_without_adding(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, phone: list,
    results: list, candidates: None,
) -> None:
    """With Add to cart off, unknown products are still taught, but not added."""
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.rohlik_barcode_add_to_cart"}, blocking=True
    )
    await scan(hass, UNKNOWN_EAN)
    assert results[-1]["result"] == "unknown"
    pending_id = _pending_id(phone)
    await _tap(hass, f"RHB_{pending_id}_S", reply_text="tužka")
    assert "remember" in phone[-1]["message"]
    await _tap(hass, f"RHB_{pending_id}_111")
    assert rohlik.added == []
    assert results[-1]["result"] == "linked"


@pytest.mark.parametrize(
    "action",
    ["RHB_deadbeef_111", "RHB_{id}_1", "RHB_{id}_333", "RHB_{id}_x", "RHB_{id}", "OTHER_{id}_111"],
)
async def test_bad_actions_are_ignored(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, phone: list,
    results: list, candidates: None, action: str,
) -> None:
    """Unknown pending IDs and out-of-range choices do nothing."""
    await scan(hass, UNKNOWN_EAN)
    pending_id = _pending_id(phone)
    await _tap(hass, f"RHB_{pending_id}_S", reply_text="tužka")
    sent = len(phone)
    await _tap(hass, action.format(id=pending_id))
    assert rohlik.added == []
    assert len(phone) == sent
    assert hass.states.get("sensor.rohlik_barcode_pending_products").state == "1"


async def test_double_tap_resolves_once(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, phone: list, candidates: None
) -> None:
    """Two phones answering the same notification add the product once."""
    await scan(hass, UNKNOWN_EAN)
    pending_id = _pending_id(phone)
    await _tap(hass, f"RHB_{pending_id}_S", reply_text="tužka")
    hass.bus.async_fire("mobile_app_notification_action", {"action": f"RHB_{pending_id}_111"})
    hass.bus.async_fire("mobile_app_notification_action", {"action": f"RHB_{pending_id}_222"})
    await hass.async_block_till_done()
    assert len(rohlik.added) == 1


async def test_pending_expires(
    hass: HomeAssistant, setup: MockConfigEntry, phone: list, freezer: FrozenDateTimeFactory
) -> None:
    """Pending scans are dropped after 24 hours and their notification cleared."""
    await scan(hass, UNKNOWN_EAN)
    pending_id = _pending_id(phone)
    freezer.tick(timedelta(hours=25))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert hass.states.get("sensor.rohlik_barcode_pending_products").state == "0"
    assert phone[-1]["message"] == "clear_notification"
    assert phone[-1]["data"]["tag"] == f"rohlik_barcode_{pending_id}"


async def test_pending_survives_restart(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, phone: list, candidates: None
) -> None:
    """A notification answered after a reload still resolves its pending scan."""
    await scan(hass, UNKNOWN_EAN)
    pending_id = _pending_id(phone)
    await _tap(hass, f"RHB_{pending_id}_S", reply_text="tužka")
    assert await hass.config_entries.async_reload(setup.entry_id)
    await hass.async_block_till_done()
    await _tap(hass, f"RHB_{pending_id}_111")
    assert rohlik.added == [(111, 1)]


async def test_link_action_resolves_pending(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, phone: list, results: list
) -> None:
    """Linking a pending barcode by ID clears its notification; add_to_cart adds its quantity."""
    await scan(hass, UNKNOWN_EAN)
    await scan(hass, UNKNOWN_EAN)
    pending_id = _pending_id(phone)
    await hass.services.async_call(
        DOMAIN, "link", {"barcode": UNKNOWN_EAN, "product_id": 333, "add_to_cart": True},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert rohlik.added == [(333, 2)]
    assert phone[-1] == {
        "title": "Added to the cart", "message": "#333 (×2)",
        "data": {"tag": f"rohlik_barcode_{pending_id}"},
    }
    assert hass.states.get("sensor.rohlik_barcode_pending_products").state == "0"


async def test_block_resolves_pending(
    hass: HomeAssistant, setup: MockConfigEntry, phone: list, results: list
) -> None:
    """Blocking a pending barcode drops it; later scans are ignored."""
    await scan(hass, UNKNOWN_EAN)
    await hass.services.async_call(DOMAIN, "block", {"barcode": UNKNOWN_EAN}, blocking=True)
    assert hass.states.get("sensor.rohlik_barcode_pending_products").state == "0"
    await scan(hass, UNKNOWN_EAN)
    assert results[-1]["result"] == "ignored"


@pytest.mark.parametrize(
    "options", [{CONF_OPEN_FOOD_FACTS: True, "notify": ["mobile_app_phone"], "update_list": False}]
)
async def test_open_food_facts_suggestions(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, phone: list,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """The Open Food Facts name is searched (favourites first) and shown as a hint."""
    aioclient_mock.get(
        OFF_URL,
        json={"status": 1, "product": {"product_name_cs": "Tužka", "brands": "Faber-Castell, X"}},
    )
    rohlik.search_results = lambda query, favourite: [PENCIL_SET] if favourite else [PENCIL, PENCIL_SET]
    await scan(hass, UNKNOWN_EAN)

    request = aioclient_mock.mock_calls[0]
    assert request[1].path.endswith(f"/{UNKNOWN_EAN}.json")
    assert "product_name_cs" in request[1].query["fields"]
    assert rohlik.searches[0] == {
        "config_entry_id": rohlik.entry.entry_id, "product_name": "Faber-Castell Tužka",
        "limit": 2, "favourite": True,
    }
    message = phone[-1]["message"]
    assert message.splitlines()[0] == f"{UNKNOWN_EAN} · Faber-Castell Tužka"
    # The favourite ranks first.
    assert message.splitlines()[1].startswith("1. Faber-Castell sada tužek")
    assert message.splitlines()[2].startswith("2. Faber-Castell tužka")

    # A second unknown scan of the same EAN within the cache period makes no new request.
    pending_id = _pending_id(phone)
    await _tap(hass, f"RHB_{pending_id}_222")
    await hass.services.async_call(DOMAIN, "unlink", {"barcode": UNKNOWN_EAN}, blocking=True)
    await scan(hass, UNKNOWN_EAN)
    assert aioclient_mock.call_count == 1


@pytest.mark.parametrize(
    "options", [{CONF_OPEN_FOOD_FACTS: True, "notify": ["mobile_app_phone"], "update_list": False}]
)
async def test_open_food_facts_down(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, phone: list,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """If Open Food Facts fails, the household is still asked, with Search only."""
    aioclient_mock.get(OFF_URL, status=500)
    await scan(hass, UNKNOWN_EAN)
    assert rohlik.searches == []
    assert [a["title"] for a in phone[-1]["data"]["actions"]] == ["Search"]


async def test_czech_notification(
    hass: HomeAssistant, setup: MockConfigEntry, phone: list
) -> None:
    """Notifications follow Home Assistant's language."""
    hass.config.language = "cs"
    await scan(hass, UNKNOWN_EAN)
    assert phone[-1]["title"] == "Neznámý výrobek"
    assert phone[-1]["data"]["actions"][0]["title"] == "Hledat"


async def test_answer_after_shop_change_links_without_adding(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, phone: list,
    results: list, candidates: None,
) -> None:
    """A Czech pending scan answered after the account moved to Knuspr.de is not added there."""
    await scan(hass, UNKNOWN_EAN)
    pending_id = _pending_id(phone)
    await _tap(hass, f"RHB_{pending_id}_S", reply_text="tužka")
    hass.config_entries.async_update_entry(rohlik.entry, data={"site": "de"})
    await _tap(hass, f"RHB_{pending_id}_111")
    assert rohlik.added == []
    assert (results[-1]["result"], results[-1]["shop"]) == ("linked", "cz")
