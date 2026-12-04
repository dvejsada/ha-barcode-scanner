"""Product names (display only), sharing taught products, and the v1 → v2 data migration."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

from freezegun.api import FrozenDateTimeFactory
import pytest

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util

from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)

from custom_components.rohlik_barcode import manager as manager_module
from custom_components.rohlik_barcode.const import (
    CONF_ROHLIK_ENTRY_ID,
    CONF_ROHLIK_UNIQUE_ID,
    DOMAIN,
    STORAGE_KEY,
)

from .conftest import BUTTER_EAN, BUTTER_ID, BUTTER_NAME, UNKNOWN_EAN, FakeRohlik, scan

BUTTER_URL = f"https://www.rohlik.cz/api/v1/products/{BUTTER_ID}"
A = {"id": 111, "name": "Pencil A", "amount": "", "price": ""}
EANS = ["4006381333931", "4006381333948", "5449000000996", "4006381333924"]


def _calls(aioclient_mock: AiohttpClientMocker, url: str) -> int:
    return sum(1 for _method, called, *_ in aioclient_mock.mock_calls if str(called) == url)


async def _link(hass: HomeAssistant, barcode: str, product_id: int) -> None:
    await hass.services.async_call(
        DOMAIN, "link", {"barcode": barcode, "product_id": product_id}, blocking=True
    )


async def _share(hass: HomeAssistant, **data: Any) -> dict[str, Any]:
    return await hass.services.async_call(
        DOMAIN, "share", data, blocking=True, return_response=True
    )


# Names


async def test_name_is_fetched_and_cached(
    hass: HomeAssistant, setup: MockConfigEntry, results: list, aioclient_mock: AiohttpClientMocker
) -> None:
    """A built-in product's name comes from the shop once, then from the cache."""
    await scan(hass, BUTTER_EAN)
    await scan(hass, BUTTER_EAN)
    assert [r["product_name"] for r in results] == [BUTTER_NAME, BUTTER_NAME]
    assert _calls(aioclient_mock, BUTTER_URL) == 1
    _method, _url, _data, headers = aioclient_mock.mock_calls[0]
    assert headers["User-Agent"].startswith("HomeAssistant-RohlikBarcode/")


async def test_slow_name_does_not_hold_up_scans(
    hass: HomeAssistant, setup: MockConfigEntry, results: list,
    aioclient_mock: AiohttpClientMocker, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The scan waits at most NAME_WAIT for a name; the name arrives for the next scan."""
    monkeypatch.setattr(manager_module, "NAME_WAIT", 0.05)
    aioclient_mock.clear_requests()

    async def slow(method: str, url: Any, data: Any) -> AiohttpClientMockResponse:
        await asyncio.sleep(0.3)
        return AiohttpClientMockResponse(method, url, json={"id": BUTTER_ID, "name": BUTTER_NAME})

    aioclient_mock.get(BUTTER_URL, side_effect=slow)
    await scan(hass, BUTTER_EAN)
    assert results[-1]["result"] == "added"
    assert results[-1]["product_name"] is None
    await asyncio.sleep(0.4)
    await scan(hass, BUTTER_EAN)
    assert results[-1]["product_name"] == BUTTER_NAME


async def test_failed_names_back_off_then_pause(
    hass: HomeAssistant, setup: MockConfigEntry, results: list,
    aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory,
) -> None:
    """A failure isn't retried for 10 minutes; five in a row pause all requests for an hour."""
    aioclient_mock.clear_requests()
    aioclient_mock.get(BUTTER_URL, status=403)
    await scan(hass, BUTTER_EAN)
    await scan(hass, BUTTER_EAN)
    assert results[-1]["result"] == "added" and results[-1]["product_name"] is None
    assert _calls(aioclient_mock, BUTTER_URL) == 1
    for _ in range(4):
        freezer.tick(timedelta(minutes=11))
        await scan(hass, BUTTER_EAN)
    assert _calls(aioclient_mock, BUTTER_URL) == 5
    freezer.tick(timedelta(minutes=11))
    await scan(hass, BUTTER_EAN)
    assert _calls(aioclient_mock, BUTTER_URL) == 5  # paused
    freezer.tick(timedelta(hours=1))
    await scan(hass, BUTTER_EAN)
    assert _calls(aioclient_mock, BUTTER_URL) == 6


async def test_missing_products_do_not_pause_names(
    hass: HomeAssistant, setup: MockConfigEntry, results: list,
    aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory,
) -> None:
    """A 404 means the product is gone, not that the shop is down: no pause."""
    aioclient_mock.clear_requests()
    aioclient_mock.get(BUTTER_URL, status=404)
    for _ in range(6):
        await scan(hass, BUTTER_EAN)
        await hass.async_block_till_done()
        freezer.tick(timedelta(minutes=11))
    assert _calls(aioclient_mock, BUTTER_URL) == 6
    assert results[-1]["product_name"] is None


async def test_old_name_is_used_and_refreshed(
    hass: HomeAssistant, setup: MockConfigEntry, results: list,
    aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory,
) -> None:
    """A name older than 30 days is refreshed; if that fails, the old name is still shown."""
    await scan(hass, BUTTER_EAN)
    freezer.tick(timedelta(days=31))
    aioclient_mock.clear_requests()
    aioclient_mock.get(BUTTER_URL, status=500)
    await scan(hass, BUTTER_EAN)
    assert results[-1]["product_name"] == BUTTER_NAME
    assert _calls(aioclient_mock, BUTTER_URL) == 1

    freezer.tick(timedelta(minutes=11))
    aioclient_mock.clear_requests()
    aioclient_mock.get(BUTTER_URL, json={"id": BUTTER_ID, "name": "Miil Máslo 82% nové"})
    await scan(hass, BUTTER_EAN)
    await hass.async_block_till_done()
    await scan(hass, BUTTER_EAN)
    assert results[-1]["product_name"] == "Miil Máslo 82% nové"
    assert _calls(aioclient_mock, BUTTER_URL) == 1  # fresh again: no more requests


async def test_taught_name_comes_from_the_search(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, phone: list,
    results: list, aioclient_mock: AiohttpClientMocker,
) -> None:
    """Teaching caches the chosen candidate's name: no request to the shop."""
    rohlik.search_results = lambda q, f: [A]
    await scan(hass, UNKNOWN_EAN)
    pid = phone[-1]["data"]["tag"].removeprefix("rohlik_barcode_")
    hass.bus.async_fire("mobile_app_notification_action", {"action": f"RHB_{pid}_S", "reply_text": "p"})
    await hass.async_block_till_done()
    hass.bus.async_fire("mobile_app_notification_action", {"action": f"RHB_{pid}_111"})
    await hass.async_block_till_done()
    await scan(hass, UNKNOWN_EAN)
    assert results[-1]["product_name"] == "Pencil A"
    assert aioclient_mock.call_count == 0


# Sharing


async def test_share_selects_only_what_is_missing(
    hass: HomeAssistant, setup: MockConfigEntry
) -> None:
    """Missing from the built-in list: shared. Same ID: not. Conflict: on request. Blocked: never."""
    await _link(hass, EANS[0], 111)
    await _link(hass, EANS[1], 222)
    await _link(hass, BUTTER_EAN, BUTTER_ID)  # same as built in
    await _link(hass, "8594003963759", 999)  # built in as 1418917: a substitute
    await hass.services.async_call(DOMAIN, "block", {"barcode": EANS[2]}, blocking=True)

    response = await _share(hass, exclude=[EANS[1]])
    assert (response["count"], response["remaining"]) == (1, 0)
    assert response["products"] == [{"shop": "cz", "barcode": EANS[0], "product_id": 111, "name": None}]

    response = await _share(hass, include_conflicts=True, include_shared=True)
    assert [p["barcode"] for p in response["products"]] == [EANS[0], EANS[1], "8594003963759"]


async def test_share_link(hass: HomeAssistant, setup: MockConfigEntry) -> None:
    """The link pre-fills the issue form with `<shop> <ean> <id>` lines, nothing else."""
    await _link(hass, EANS[0], 111)
    await _link(hass, EANS[1], 222)
    url = (await _share(hass))["url"]
    parts = urlsplit(url)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == (
        "https://github.com/dvejsada/ha-barcode-scanner/issues/new"
    )
    assert parse_qs(parts.query) == {
        "template": ["add-products.yml"],
        "title": ["Add 2 products"],
        "products": [f"cz {EANS[0]} 111\ncz {EANS[1]} 222"],
    }
    assert "%0A" in url and " " not in url


async def test_share_batches(
    hass: HomeAssistant, setup: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Each call gives the next batch; nothing again for 60 days; then offered again."""
    await _link(hass, EANS[0], 111)
    first = await _share(hass)
    assert [p["barcode"] for p in first["products"]] == [EANS[0]]
    await _link(hass, EANS[1], 222)
    freezer.tick(timedelta(minutes=5))
    assert [p["barcode"] for p in (await _share(hass))["products"]] == [EANS[1]]
    assert (await _share(hass))["count"] == 0
    again = await _share(hass, include_shared=True)
    assert again["count"] == 2
    freezer.tick(timedelta(hours=2))
    assert (await _share(hass))["count"] == 0
    freezer.tick(timedelta(days=60))
    assert (await _share(hass))["count"] == 2
    # Re-linking makes a barcode new again.
    freezer.tick(timedelta(hours=2))
    await _link(hass, EANS[0], 112)
    assert [p["product_id"] for p in (await _share(hass))["products"]] == [112]


async def test_share_cap(hass: HomeAssistant, setup: MockConfigEntry) -> None:
    """At most 100 lines per link; the rest come with the next press."""
    database = hass.data[DOMAIN]
    for n in range(105):
        database.link("cz", f"{4000000000000 + n}", 1000 + n, "action")
    response = await _share(hass)
    assert (response["count"], response["remaining"]) == (100, 5)
    assert len(response["url"]) < 6000
    # The next call, as the notification says, gives the rest.
    response = await _share(hass)
    assert (response["count"], response["remaining"]) == (5, 0)
    assert response["products"][0]["barcode"] == "4000000000100"


async def test_share_conflicts_on_request_right_after_a_share(
    hass: HomeAssistant, setup: MockConfigEntry
) -> None:
    """include_conflicts works even just after another share."""
    await _link(hass, EANS[0], 111)
    await _link(hass, "8594003963759", 999)  # a conflict
    assert (await _share(hass))["count"] == 1
    response = await _share(hass, include_conflicts=True)
    assert [p["barcode"] for p in response["products"]] == ["8594003963759"]


async def test_share_rejects_a_bad_exclude(hass: HomeAssistant, setup: MockConfigEntry) -> None:
    with pytest.raises(ServiceValidationError):
        await _share(hass, exclude=["not-a-barcode"])


async def test_share_button_notifies(
    hass: HomeAssistant, setup: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """The button shows the link and each product with its cached name."""
    await scan(hass, BUTTER_EAN)  # caches the butter's name
    hass.data[DOMAIN].unlink("cz", BUTTER_EAN)
    await _link(hass, EANS[0], BUTTER_ID)
    hass.data[DOMAIN].set_name("cz", 222, "Evil [x](http://y) <b>")
    await _link(hass, EANS[1], 222)
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.rohlik_barcode_share_taught_products"}, blocking=True
    )
    notifications = hass.data["persistent_notification"]
    note = notifications[f"rohlik_barcode_share_cz_{EANS[0]}"]
    assert note["title"] == "Share taught products"
    assert "ready to share with everyone: 2." in note["message"]
    assert f"- cz {EANS[0]} → {BUTTER_ID}: {BUTTER_NAME}" in note["message"]
    assert f"- cz {EANS[1]} → 222: Evil \\[x\\]\\(http://y\\) \\<b\\>" in note["message"]
    assert "](https://github.com/dvejsada/ha-barcode-scanner/issues/new?" in note["message"]
    assert "public GitHub issue" in note["message"]

    # Pressing again doesn't replace the unsent link.
    await _link(hass, EANS[3], 333)
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.rohlik_barcode_share_taught_products"}, blocking=True
    )
    assert f"- cz {EANS[0]}" in notifications[f"rohlik_barcode_share_cz_{EANS[0]}"]["message"]
    assert f"- cz {EANS[3]} → 333" in notifications[f"rohlik_barcode_share_cz_{EANS[3]}"]["message"]


async def test_share_button_with_nothing_to_share(hass: HomeAssistant, setup: MockConfigEntry) -> None:
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.rohlik_barcode_share_taught_products"}, blocking=True
    )
    assert "Nothing new to share" in hass.data["persistent_notification"]["rohlik_barcode_share"]["message"]


# Migration


async def test_migration_from_version_1(
    hass: HomeAssistant, hass_storage: dict[str, Any], rohlik: FakeRohlik, phone: list,
    results: list, options: dict[str, Any], aioclient_mock: AiohttpClientMocker,
) -> None:
    """Names move to the name cache (empty ones skipped); mappings get `shared`."""
    hass_storage[STORAGE_KEY] = {
        "version": 1,
        "key": STORAGE_KEY,
        "data": {
            "mappings": {
                "cz": {
                    EANS[0]: {"id": 111, "name": "Pencil A", "source": "teaching", "created": dt_util.utcnow().isoformat()},
                    EANS[1]: {"id": 222, "name": "", "source": "action", "created": dt_util.utcnow().isoformat()},
                }
            },
            "blocked": {"cz": [EANS[2]]},
            "pending": {},
            "adding_enabled": False,
        },
    }
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_ROHLIK_ENTRY_ID: rohlik.entry.entry_id, CONF_ROHLIK_UNIQUE_ID: "42"},
        options=options,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    url = "https://www.rohlik.cz/api/v1/products/111"
    aioclient_mock.get(url, json={"id": 111, "name": "Pencil A2"})
    await scan(hass, EANS[0])
    assert results[-1]["result"] == "paused"
    assert results[-1]["product_name"] in ("Pencil A", "Pencil A2")  # the old name, or the refresh if it won
    await hass.async_block_till_done()
    assert _calls(aioclient_mock, url) == 1  # a migrated name's age is unknown: refreshed
    await scan(hass, EANS[0])
    assert results[-1]["product_name"] == "Pencil A2"
    await scan(hass, EANS[2])
    assert results[-1]["result"] == "ignored"
    await hass.config_entries.async_unload(entry.entry_id)
    stored = hass_storage[STORAGE_KEY]
    assert stored["version"] == 2
    assert stored["data"]["mappings"]["cz"][EANS[0]] == {
        "id": 111, "source": "teaching", "created": stored["data"]["mappings"]["cz"][EANS[0]]["created"], "shared": None,
    }
    assert set(stored["data"]["names"]["cz"]) == {"111"}
