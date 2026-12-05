"""Keeping the built-in product list current from the repository.

Products accepted into the list reach everyone within a day, without a new
release. Only the public list is downloaded; nothing is sent.
"""

from __future__ import annotations

from datetime import datetime
import json
import logging
from typing import Any

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    BUILTIN_MAX_BYTES,
    BUILTIN_STORAGE_KEY,
    BUILTIN_STORAGE_VERSION,
    BUILTIN_TIMEOUT,
    BUILTIN_URL,
    USER_AGENT,
)
from .database import BarcodeDatabase, parse_builtin

_LOGGER = logging.getLogger(__name__)


class BuiltinUpdater:
    """Download the latest built-in list and keep the last good copy.

    The kept copy is used after a restart only with the integration version
    that downloaded it: after an update, the bundled list may be newer, so it
    applies until the next download.
    """

    def __init__(self, hass: HomeAssistant, database: BarcodeDatabase, version: str) -> None:
        self._hass = hass
        self._database = database
        self._version = version
        self._store: Store[dict[str, Any]] = Store(hass, BUILTIN_STORAGE_VERSION, BUILTIN_STORAGE_KEY)
        self._etag: str | None = None

    async def async_load(self) -> None:
        """Use the copy downloaded before the restart, if it is still valid."""
        stored = await self._store.async_load()
        if not stored or stored.get("integration_version") != self._version:
            return
        try:
            self._database.builtin = parse_builtin(stored.get("data"))
        except ValueError as err:
            _LOGGER.debug("Ignoring the stored product list: %s", err)
            return
        self._etag = stored.get("etag")

    async def async_update(self, _now: datetime | None = None) -> bool:
        """Download the list if it changed. Return True if a new list applies."""
        headers = {"User-Agent": USER_AGENT}
        if self._etag:
            headers["If-None-Match"] = self._etag
        session = async_get_clientsession(self._hass)
        try:
            async with session.get(
                BUILTIN_URL, headers=headers, timeout=aiohttp.ClientTimeout(total=BUILTIN_TIMEOUT)
            ) as response:
                if response.status == 304:
                    return False
                if response.status != 200:
                    _LOGGER.debug("Product list download: HTTP %s", response.status)
                    return False
                # read(n) returns only what has arrived so far: read to the end.
                raw = bytearray()
                async for chunk in response.content.iter_chunked(64 * 1024):
                    raw.extend(chunk)
                    if len(raw) > BUILTIN_MAX_BYTES:
                        _LOGGER.warning(
                            "The downloaded product list is too large; keeping the current one"
                        )
                        return False
                etag = response.headers.get("ETag")
        except (aiohttp.ClientError, TimeoutError) as err:
            _LOGGER.debug("Product list download failed: %s", err)
            return False
        try:
            data = json.loads(raw)
            builtin = parse_builtin(data)
        except ValueError as err:
            # A list of a newer format is expected here after a format change;
            # this version keeps what it has.
            _LOGGER.debug("Not using the downloaded product list: %s", err)
            return False
        self._database.builtin = builtin
        self._etag = etag
        await self._store.async_save(
            {
                "integration_version": self._version,
                "etag": etag,
                "downloaded": dt_util.utcnow().isoformat(),
                "data": data,
            }
        )
        _LOGGER.debug(
            "Product list updated: %s products", sum(len(by_ean) for by_ean in builtin.values())
        )
        return True
