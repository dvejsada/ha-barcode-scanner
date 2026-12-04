"""Product names from Open Food Facts, used only to suggest Rohlík products."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime
import logging

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from .const import OFF_CACHE_HIT, OFF_CACHE_MISS, OFF_TIMEOUT, OFF_URL, OFF_USER_AGENT

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class OffProduct:
    """What Open Food Facts knows about an EAN."""

    name: str
    brand: str

    @property
    def label(self) -> str:
        """Brand and name for display, without repeating the brand."""
        if self.brand and not self.name.lower().startswith(self.brand.lower()):
            return f"{self.brand} {self.name}".strip()
        return self.name or self.brand


class OpenFoodFacts:
    """Cached Open Food Facts lookups. Only the EAN is sent."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._cache: dict[tuple[str, str], tuple[datetime, OffProduct | None]] = {}

    async def lookup(self, ean: str, language: str) -> OffProduct | None:
        """Return the product, or None if unknown or the request failed."""
        key = (ean, language)
        now = dt_util.utcnow()
        if (cached := self._cache.get(key)) is not None:
            stored_at, product = cached
            if now - stored_at < (OFF_CACHE_HIT if product else OFF_CACHE_MISS):
                return product

        try:
            product = await self._fetch(ean, language)
        except (TimeoutError, aiohttp.ClientError, ValueError) as err:
            # Failures are not cached: the next scan tries again.
            _LOGGER.debug("Open Food Facts lookup of %s failed: %s", ean, err)
            return None
        self._cache[key] = (now, product)
        return product

    async def _fetch(self, ean: str, language: str) -> OffProduct | None:
        """Return the product, or None if Open Food Facts doesn't know it."""
        session = async_get_clientsession(self._hass)
        fields = f"product_name,product_name_{language},brands"
        async with (
            asyncio.timeout(OFF_TIMEOUT),
            session.get(
                OFF_URL.format(ean=ean),
                params={"fields": fields},
                headers={"User-Agent": OFF_USER_AGENT},
            ) as response,
        ):
            if response.status == 404:
                return None
            response.raise_for_status()
            data = await response.json(content_type=None)

        if not isinstance(data, dict):
            raise ValueError("unexpected response")
        product = data.get("product")
        if data.get("status") != 1 or not isinstance(product, dict):
            return None
        name = str(product.get(f"product_name_{language}") or product.get("product_name") or "").strip()
        brand = str(product.get("brands") or "").split(",")[0].strip()
        if not name and not brand:
            return None
        return OffProduct(name=name, brand=brand)
