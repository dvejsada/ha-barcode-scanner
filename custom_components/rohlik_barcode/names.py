"""Product names, for display only, from the shop's public product page.

Only a product ID is sent, without an account. The requests use their own
session with no cookie jar, so they can't be linked by cookies.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
import logging

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.util import dt as dt_util

from .const import (
    DOMAIN,
    NAME_BACKOFF,
    NAME_BREAKER_FAILURES,
    NAME_BREAKER_PAUSE,
    NAME_MAX_AGE,
    NAME_TIMEOUT,
    NAME_URL,
    SHOP_DOMAINS,
    USER_AGENT,
)
from .database import BarcodeDatabase

_LOGGER = logging.getLogger(__name__)


class ProductNames:
    """Cached product names, fetched when missing and refreshed when old."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, database: BarcodeDatabase) -> None:
        self._hass = hass
        self._entry = entry
        self._database = database
        # Created during entry setup, so Home Assistant closes it when the entry unloads.
        self._session = async_create_clientsession(hass, cookie_jar=aiohttp.DummyCookieJar())
        # Fetches in flight, so concurrent scans share one request.
        self._tasks: dict[tuple[str, int], asyncio.Task[str | None]] = {}
        # In-memory back-off per product, and a breaker for all requests.
        self._retry_after: dict[tuple[str, int], datetime] = {}
        self._failures = 0
        self._paused_until: datetime | None = None

    def cached(self, shop: str, product_id: int) -> str | None:
        """Return the cached name, even if old."""
        if (entry := self._database.name(shop, product_id)) is not None:
            return entry[0]
        return None

    def remember(self, shop: str, product_id: int, name: str | None) -> None:
        """Cache a name known from elsewhere (a search result)."""
        if name:
            self._database.set_name(shop, product_id, name)

    def is_stale(self, shop: str, product_id: int) -> bool:
        """Whether the cached name is missing or older than the maximum age."""
        entry = self._database.name(shop, product_id)
        return entry is None or entry[1] is None or dt_util.utcnow() - entry[1] > NAME_MAX_AGE

    def fetch(self, shop: str, product_id: int) -> asyncio.Task[str | None] | None:
        """Start fetching a name in the background; None if not allowed now."""
        key = (shop, product_id)
        if (task := self._tasks.get(key)) is not None:
            return task
        if shop not in SHOP_DOMAINS or not self._allowed(key):
            return None
        task = self._entry.async_create_background_task(
            self._hass, self._async_fetch(shop, product_id), f"{DOMAIN}_name"
        )
        self._tasks[key] = task
        task.add_done_callback(lambda _: self._tasks.pop(key, None))
        return task

    def refresh_if_stale(self, shop: str, product_id: int) -> None:
        """Refresh an old or missing name in the background."""
        if self.is_stale(shop, product_id):
            self.fetch(shop, product_id)

    def _allowed(self, key: tuple[str, int]) -> bool:
        now = dt_util.utcnow()
        if self._paused_until is not None and now < self._paused_until:
            return False
        retry_after = self._retry_after.get(key)
        return retry_after is None or now >= retry_after

    async def _async_fetch(self, shop: str, product_id: int) -> str | None:
        name, answered = await self._async_request(shop, product_id)
        key = (shop, product_id)
        if name is None:
            now = dt_util.utcnow()
            self._retry_after[key] = now + NAME_BACKOFF
            if answered:
                # The shop works; only this product has no name (delisted, say).
                self._failures = 0
                return None
            self._failures += 1
            if self._failures >= NAME_BREAKER_FAILURES:
                _LOGGER.info("Product names can't be fetched; pausing for %s", NAME_BREAKER_PAUSE)
                self._paused_until = now + NAME_BREAKER_PAUSE
                self._failures = 0
            return None
        self._failures = 0
        self._retry_after.pop(key, None)
        self._database.set_name(shop, product_id, name)
        return name

    async def _async_request(self, shop: str, product_id: int) -> tuple[str | None, bool]:
        """The name, and whether the shop answered properly (even without one)."""
        url = NAME_URL.format(domain=SHOP_DOMAINS[shop], product_id=product_id)
        try:
            async with (
                asyncio.timeout(NAME_TIMEOUT),
                self._session.get(url, headers={"User-Agent": USER_AGENT}) as response,
            ):
                if response.status != 200:
                    _LOGGER.debug("No name for %s/%s: HTTP %s", shop, product_id, response.status)
                    return None, response.status in (400, 404, 410)
                data = await response.json(content_type=None)
        except Exception as err:  # noqa: BLE001 - any failure only means "no name"
            _LOGGER.debug("No name for %s/%s: %s", shop, product_id, err or type(err).__name__)
            return None, False
        if not isinstance(data, dict) or not isinstance(name := data.get("name"), str):
            return None, False
        return name.strip() or None, True
