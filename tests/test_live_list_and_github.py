"""The built-in list kept current from GitHub, and sharing with a GitHub token."""

from __future__ import annotations

from datetime import timedelta
import json
from pathlib import Path
from typing import Any

from freezegun.api import FrozenDateTimeFactory
import pytest

from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util

from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.rohlik_barcode import DATA_UPDATER
from custom_components.rohlik_barcode.const import (
    BUILTIN_STORAGE_KEY,
    BUILTIN_URL,
    CONF_GITHUB_TOKEN,
    CONF_NOTIFY,
    CONF_OPEN_FOOD_FACTS,
    CONF_SHARE_AUTOMATICALLY,
    CONF_UPDATE_LIST,
    DOMAIN,
    GITHUB_API_URL,
    SHARE_CONFIRMATIONS,
    SHARE_DELAY,
)
from custom_components.rohlik_barcode.database import parse_builtin

from .conftest import BUTTER_EAN, BUTTER_ID, UNKNOWN_EAN, FakeRohlik, scan
from .products_script import products_script as ps

ISSUES_URL = f"{GITHUB_API_URL}/issues"
TOKEN = "github_pat_test"
EANS = ["4006381333931", "4006381333948"]


def _list(*rows: tuple[str, int]) -> dict[str, Any]:
    return {"version": 2, "products": [{"ean": ean, "shops": {"cz": pid}} for ean, pid in rows]}


def _remote(aioclient_mock: AiohttpClientMocker, **response: Any) -> None:
    """Answer the list download with this instead of 'unchanged'."""
    aioclient_mock.clear_requests()
    aioclient_mock.get(BUILTIN_URL, **response)


def _issues(aioclient_mock: AiohttpClientMocker) -> list[tuple[Any, Any, Any, Any]]:
    return [call for call in aioclient_mock.mock_calls if str(call[1]) == ISSUES_URL]


async def _link(hass: HomeAssistant, barcode: str, product_id: int) -> None:
    await hass.services.async_call(
        DOMAIN, "link", {"barcode": barcode, "product_id": product_id}, blocking=True
    )


async def _press_share(hass: HomeAssistant) -> None:
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.rohlik_barcode_share_taught_products"}, blocking=True
    )
    await hass.async_block_till_done()


def _notifications(hass: HomeAssistant) -> dict[str, dict[str, Any]]:
    return persistent_notification._async_get_or_create_notifications(hass)


# Parsing the list


def test_parse_builtin_rejects_anything_invalid() -> None:
    assert parse_builtin(_list((EANS[0], 5))) == {"cz": {EANS[0]: 5}}
    for bad in (
        {"version": 3, "products": []},
        {"version": 2},
        _list(("4006381333932", 5)),  # wrong check digit
        _list((EANS[0], 0)),
        {"version": 2, "products": [{"ean": EANS[0], "shops": {"xx": 5}}]},
        {"version": 2, "products": [{"ean": EANS[0], "shops": {"cz": True}}]},
        {"version": 2, "products": [{"ean": EANS[0], "shops": {}}]},
        [],
    ):
        with pytest.raises(ValueError):
            parse_builtin(bad)


# The live list


@pytest.mark.parametrize("options", [{CONF_NOTIFY: ["mobile_app_phone"], CONF_OPEN_FOOD_FACTS: False}])
async def test_downloaded_list_applies_at_once(
    hass: HomeAssistant, rohlik: FakeRohlik, aioclient_mock: AiohttpClientMocker,
    options: dict[str, Any], results: list, hass_storage: dict[str, Any],
) -> None:
    """A product accepted on GitHub is known on the next download, without an update."""
    _remote(aioclient_mock, json=_list((UNKNOWN_EAN, 777)), headers={"ETag": '"v1"'})
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"rohlik_entry_id": rohlik.entry.entry_id, "rohlik_unique_id": "42"},
        options=options,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    await scan(hass, UNKNOWN_EAN)
    assert results[-1]["result"] == "added"
    assert rohlik.added == [(777, 1)]
    # The new list replaces the bundled one: butter isn't in it.
    assert hass.data[DOMAIN].lookup("cz", BUTTER_EAN).product_id is None
    stored = hass_storage[BUILTIN_STORAGE_KEY]["data"]
    assert stored["etag"] == '"v1"' and stored["integration_version"] == "0.3.0"

    # The next day: asked with the ETag; unchanged.
    _remote(aioclient_mock, status=304)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(hours=25))
    await hass.async_block_till_done()
    assert aioclient_mock.mock_calls[0][3]["If-None-Match"] == '"v1"'
    assert hass.data[DOMAIN].lookup("cz", UNKNOWN_EAN).product_id == 777


@pytest.mark.parametrize(
    "response",
    [
        {"json": {"version": 3, "products": []}},
        {"text": "not json"},
        {"json": _list(("4006381333932", 5))},
        {"status": 500},
    ],
)
@pytest.mark.parametrize("options", [{CONF_NOTIFY: [], CONF_OPEN_FOOD_FACTS: False}])
async def test_bad_download_keeps_the_list(
    hass: HomeAssistant, rohlik: FakeRohlik, aioclient_mock: AiohttpClientMocker,
    options: dict[str, Any], response: dict[str, Any],
) -> None:
    _remote(aioclient_mock, **response)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"rohlik_entry_id": rohlik.entry.entry_id, "rohlik_unique_id": "42"},
        options=options,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 1
    assert hass.data[DOMAIN].lookup("cz", BUTTER_EAN).product_id == BUTTER_ID


async def test_no_download_when_off(
    hass: HomeAssistant, setup: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    assert not any(str(call[1]) == BUILTIN_URL for call in aioclient_mock.mock_calls)


@pytest.mark.parametrize(("version", "used"), [("0.3.0", True), ("0.1.0", False)])
async def test_stored_list_after_restart(
    hass: HomeAssistant, rohlik: FakeRohlik, phone: list, results: list,
    hass_storage: dict[str, Any], version: str, used: bool,
) -> None:
    """The copy downloaded before the restart applies, unless another version downloaded it."""
    hass_storage[BUILTIN_STORAGE_KEY] = {
        "version": 1, "minor_version": 1, "key": BUILTIN_STORAGE_KEY,
        "data": {"integration_version": version, "etag": '"v1"', "data": _list((UNKNOWN_EAN, 777))},
    }
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"rohlik_entry_id": rohlik.entry.entry_id, "rohlik_unique_id": "42"},
        options={CONF_NOTIFY: [], CONF_OPEN_FOOD_FACTS: False, CONF_UPDATE_LIST: False},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert (hass.data[DOMAIN].lookup("cz", UNKNOWN_EAN).product_id == 777) is used
    assert (hass.data[DOMAIN].lookup("cz", BUTTER_EAN).product_id == BUTTER_ID) is not used
    assert hass.data[DATA_UPDATER] is not None


# Sharing with a token


def _github(aioclient_mock: AiohttpClientMocker, status: int = 201, number: int = 7) -> None:
    aioclient_mock.post(
        ISSUES_URL,
        status=status,
        json={"number": number, "html_url": f"https://github.com/dvejsada/ha-barcode-scanner/issues/{number}"},
    )


@pytest.mark.parametrize(
    "options",
    [{CONF_NOTIFY: ["mobile_app_phone"], CONF_OPEN_FOOD_FACTS: False, CONF_UPDATE_LIST: False,
      CONF_GITHUB_TOKEN: TOKEN}],
)
async def test_button_creates_the_issue(
    hass: HomeAssistant, setup: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """With a token the button sends the issue: the repository's check accepts its text."""
    _github(aioclient_mock)
    await _link(hass, EANS[0], 111)
    await _link(hass, EANS[1], 222)
    await _press_share(hass)

    [(_method, _url, payload, headers)] = _issues(aioclient_mock)
    assert headers["Authorization"] == f"Bearer {TOKEN}"
    assert payload["title"] == "Add 2 products"
    assert payload["labels"] == ["products"]
    report = ps.parse(payload["body"], {})
    assert not report.errors
    assert [line.text for line in report.lines] == [f"cz {EANS[0]} 111", f"cz {EANS[1]} 222"]
    assert ps.confirmed(payload["body"])

    assert "issues/7" in _notifications(hass)[f"{DOMAIN}_share_7"]["message"]
    # Shared: the next press has nothing new.
    await _press_share(hass)
    assert len(_issues(aioclient_mock)) == 1
    assert "Nothing new" in _notifications(hass)[f"{DOMAIN}_share"]["message"]


@pytest.mark.parametrize(
    "options",
    [{CONF_NOTIFY: [], CONF_OPEN_FOOD_FACTS: False, CONF_UPDATE_LIST: False, CONF_GITHUB_TOKEN: TOKEN}],
)
@pytest.mark.parametrize(("status", "text"), [(401, "refused the token"), (500, "tried again")])
async def test_failed_share_is_not_marked(
    hass: HomeAssistant, setup: MockConfigEntry, aioclient_mock: AiohttpClientMocker,
    status: int, text: str,
) -> None:
    _github(aioclient_mock, status=status)
    await _link(hass, EANS[0], 111)
    await _press_share(hass)
    assert text in _notifications(hass)[f"{DOMAIN}_share_failed"]["message"]
    # Not marked shared: offered again.
    response = await hass.services.async_call(DOMAIN, "share", {}, blocking=True, return_response=True)
    assert response["count"] == 1


@pytest.mark.parametrize(
    "options",
    [{CONF_NOTIFY: ["mobile_app_phone"], CONF_OPEN_FOOD_FACTS: False, CONF_UPDATE_LIST: False,
      CONF_GITHUB_TOKEN: TOKEN, CONF_SHARE_AUTOMATICALLY: True}],
)
async def test_automatic_share_after_teaching(
    hass: HomeAssistant, setup: MockConfigEntry, rohlik: FakeRohlik, phone: list,
    aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory,
) -> None:
    """Products taught close together go into one issue, a while after the last one."""
    _github(aioclient_mock)
    await hass.async_block_till_done(wait_background_tasks=True)
    rohlik.search_results = lambda q, f: [{"id": 111, "name": "Pencil", "amount": "", "price": ""}]
    await scan(hass, UNKNOWN_EAN)
    pid = phone[-1]["data"]["tag"].removeprefix("rohlik_barcode_")
    hass.bus.async_fire("mobile_app_notification_action", {"action": f"RHB_{pid}_S", "reply_text": "p"})
    await hass.async_block_till_done()
    hass.bus.async_fire("mobile_app_notification_action", {"action": f"RHB_{pid}_111"})
    await hass.async_block_till_done()
    assert hass.data[DOMAIN].lookup("cz", UNKNOWN_EAN).product_id == 111

    freezer.tick(SHARE_DELAY / 2)
    async_fire_time_changed(hass)
    await _link(hass, EANS[1], 222)
    freezer.tick(SHARE_DELAY / 2 + timedelta(seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert _issues(aioclient_mock) == []  # the second product restarted the wait

    freezer.tick(SHARE_DELAY)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    [(_m, _u, payload, _h)] = _issues(aioclient_mock)
    assert payload["title"] == "Add 2 products"
    # An automatic share that worked leaves no notification.
    assert not any(key.startswith(f"{DOMAIN}_share") for key in _notifications(hass))


@pytest.mark.parametrize(
    "options",
    [{CONF_NOTIFY: [], CONF_OPEN_FOOD_FACTS: False, CONF_UPDATE_LIST: False, CONF_GITHUB_TOKEN: TOKEN}],
)
async def test_no_automatic_share_unless_chosen(
    hass: HomeAssistant, setup: MockConfigEntry, aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    await _link(hass, EANS[0], 111)
    freezer.tick(SHARE_DELAY * 2)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert _issues(aioclient_mock) == []


# Options


@pytest.mark.parametrize(
    ("user_input", "check_status", "errors", "stored_token"),
    [
        ({CONF_SHARE_AUTOMATICALLY: True}, None, {CONF_SHARE_AUTOMATICALLY: "token_required"}, None),
        ({CONF_GITHUB_TOKEN: " bad "}, 401, {CONF_GITHUB_TOKEN: "invalid_token"}, None),
        ({CONF_GITHUB_TOKEN: "x"}, 503, {CONF_GITHUB_TOKEN: "cannot_connect"}, None),
        ({CONF_GITHUB_TOKEN: f" {TOKEN} ", CONF_SHARE_AUTOMATICALLY: True}, 200, {}, TOKEN),
        ({CONF_GITHUB_TOKEN: "  "}, None, {}, None),
    ],
)
async def test_options_check_the_token(
    hass: HomeAssistant, setup: MockConfigEntry, aioclient_mock: AiohttpClientMocker,
    user_input: dict[str, Any], check_status: int | None, errors: dict[str, str],
    stored_token: str | None,
) -> None:
    if check_status is not None:
        aioclient_mock.get(GITHUB_API_URL, status=check_status, json={"full_name": "x"})
    result = await hass.config_entries.options.async_init(setup.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_OPEN_FOOD_FACTS: False, CONF_UPDATE_LIST: False, **user_input}
    )
    if errors:
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == errors
        return
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert setup.options.get(CONF_GITHUB_TOKEN) == stored_token
    if stored_token:
        [(_m, _u, _d, headers)] = [c for c in aioclient_mock.mock_calls if str(c[1]) == GITHUB_API_URL]
        assert headers["Authorization"] == f"Bearer {TOKEN}"


def test_issue_body_matches_the_form() -> None:
    """The confirmations the integration ticks are the form's own labels."""
    form = (Path(__file__).resolve().parent.parent / ".github/ISSUE_TEMPLATE/add-products.yml").read_text(
        encoding="utf-8"
    )
    for text in SHARE_CONFIRMATIONS:
        assert f"- label: {text}" in form


@pytest.mark.parametrize("options", [{CONF_NOTIFY: [], CONF_OPEN_FOOD_FACTS: False}])
async def test_large_list_is_read_whole(
    hass: HomeAssistant, rohlik: FakeRohlik, aioclient_mock: AiohttpClientMocker,
    options: dict[str, Any],
) -> None:
    """A list larger than one network chunk is read to the end."""
    def ean13(body: str) -> str:
        total = sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(body))
        return body + str((10 - total % 10) % 10)

    rows = [(ean13(f"{400000000000 + n}"), 1000 + n) for n in range(3000)]
    data = _list(*rows)
    assert len(json.dumps(data)) > 128 * 1024
    _remote(aioclient_mock, json=data)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"rohlik_entry_id": rohlik.entry.entry_id, "rohlik_unique_id": "42"},
        options=options,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert len(hass.data[DOMAIN].builtin["cz"]) == len(rows)


@pytest.mark.parametrize(
    "options",
    [{CONF_NOTIFY: [], CONF_OPEN_FOOD_FACTS: False, CONF_UPDATE_LIST: False, CONF_GITHUB_TOKEN: TOKEN}],
)
async def test_rate_limit_is_not_a_bad_token(
    hass: HomeAssistant, setup: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(ISSUES_URL, status=403, headers={"Retry-After": "60"}, json={})
    await _link(hass, EANS[0], 111)
    await _press_share(hass)
    message = _notifications(hass)[f"{DOMAIN}_share_failed"]["message"]
    assert "tried again" in message and "refused" not in message


@pytest.mark.parametrize(
    "options",
    [{CONF_NOTIFY: [], CONF_OPEN_FOOD_FACTS: False, CONF_UPDATE_LIST: False,
      CONF_GITHUB_TOKEN: TOKEN, CONF_SHARE_AUTOMATICALLY: True}],
)
async def test_share_action_only_previews_with_automatic_sharing(
    hass: HomeAssistant, setup: MockConfigEntry, aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Looking at the link doesn't keep the products from being sent."""
    _github(aioclient_mock)
    # Let the share at startup finish (nothing to share then).
    await hass.async_block_till_done(wait_background_tasks=True)
    await _link(hass, EANS[0], 111)
    for _ in range(2):
        response = await hass.services.async_call(DOMAIN, "share", {}, blocking=True, return_response=True)
        assert response["count"] == 1
    freezer.tick(SHARE_DELAY + timedelta(seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(_issues(aioclient_mock)) == 1
