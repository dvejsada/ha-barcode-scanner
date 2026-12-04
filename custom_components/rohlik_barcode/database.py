"""Built-in and household barcode databases."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import STORAGE_KEY, STORAGE_SAVE_DELAY, STORAGE_VERSION

BUILTIN_PATH = Path(__file__).parent / "data" / "products.json"


@dataclass(frozen=True, slots=True)
class Product:
    """A product in one shop."""

    id: int
    name: str


@dataclass(frozen=True, slots=True)
class Lookup:
    """Result of looking an EAN up."""

    product: Product | None = None
    blocked: bool = False


def load_builtin(path: Path = BUILTIN_PATH) -> dict[str, dict[str, Product]]:
    """Load the built-in database as {shop: {ean: Product}}. Blocking I/O."""
    with path.open(encoding="utf-8") as file:
        data = json.load(file)
    builtin: dict[str, dict[str, Product]] = {}
    for row in data["products"]:
        for shop, entry in row["shops"].items():
            builtin.setdefault(shop, {})[row["ean"]] = Product(int(entry["id"]), entry["name"])
    return builtin


def _upgrade_pending(item: dict[str, Any]) -> dict[str, Any]:
    """Fill in keys a pending scan stored by an older version lacks."""
    return {
        # Older versions searched before storing, so a stored scan was searched.
        "searched": True,
        "adding": True,
        "hint": None,
        "candidates": [],
        **item,
    }


class BarcodeDatabase:
    """Household mappings, blocked barcodes and pending scans, over the built-in file."""

    def __init__(self, hass: HomeAssistant, builtin: dict[str, dict[str, Product]]) -> None:
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self._builtin = builtin
        self._data: dict[str, Any] = {
            "mappings": {},
            "blocked": {},
            "pending": {},
            "adding_enabled": True,
        }

    async def async_load(self) -> None:
        """Load the household data."""
        if stored := await self._store.async_load():
            self._data = {
                "mappings": stored.get("mappings", {}),
                "blocked": stored.get("blocked", {}),
                "pending": {
                    pending_id: _upgrade_pending(item)
                    for pending_id, item in stored.get("pending", {}).items()
                },
                "adding_enabled": stored.get("adding_enabled", True),
            }

    def _save(self) -> None:
        self._store.async_delay_save(lambda: self._data, STORAGE_SAVE_DELAY)

    async def async_flush(self) -> None:
        """Write pending changes now (on unload)."""
        await self._store.async_save(self._data)

    async def async_drop_pending(self) -> None:
        """Forget all pending scans and save now (when the integration is removed).

        Mappings and blocks are kept: re-adding the integration, e.g. to link
        another account, must not lose what the household taught.
        """
        self._data["pending"] = {}
        await self.async_flush()

    @property
    def adding_enabled(self) -> bool:
        """Whether scans add products to the cart (the Add to cart switch)."""
        return bool(self._data["adding_enabled"])

    @adding_enabled.setter
    def adding_enabled(self, value: bool) -> None:
        self._data["adding_enabled"] = value
        self._save()

    # Lookup: household mapping, then household block, then built-in.

    def lookup(self, shop: str, ean: str) -> Lookup:
        """Look an EAN up for one shop."""
        if mapping := self._data["mappings"].get(shop, {}).get(ean):
            return Lookup(Product(int(mapping["id"]), mapping["name"]))
        if ean in self._data["blocked"].get(shop, []):
            return Lookup(blocked=True)
        if product := self._builtin.get(shop, {}).get(ean):
            return Lookup(product)
        return Lookup()

    def link(self, shop: str, ean: str, product: Product, source: str) -> None:
        """Save a household mapping (and unblock the EAN)."""
        self._data["mappings"].setdefault(shop, {})[ean] = {
            "id": product.id,
            "name": product.name,
            "source": source,
            "created": dt_util.utcnow().isoformat(),
        }
        self._unblock(shop, ean)
        self._save()

    def block(self, shop: str, ean: str) -> None:
        """Ignore an EAN from now on (also hides a built-in mapping)."""
        self._data["mappings"].get(shop, {}).pop(ean, None)
        blocked = self._data["blocked"].setdefault(shop, [])
        if ean not in blocked:
            blocked.append(ean)
        self._save()

    def unlink(self, shop: str, ean: str) -> bool:
        """Remove a household mapping or block. Return True if there was one."""
        removed = self._data["mappings"].get(shop, {}).pop(ean, None) is not None
        removed = self._unblock(shop, ean) or removed
        self._save()
        return removed

    def _unblock(self, shop: str, ean: str) -> bool:
        blocked = self._data["blocked"].get(shop, [])
        if ean in blocked:
            blocked.remove(ean)
            return True
        return False

    # Pending scans

    @property
    def pending(self) -> dict[str, dict[str, Any]]:
        """Pending scans by ID. Mutate only through the methods below."""
        return self._data["pending"]

    def find_pending(self, shop: str, ean: str) -> str | None:
        """Return the ID of the pending scan for (shop, EAN), if any."""
        for pending_id, item in self._data["pending"].items():
            if item["shop"] == shop and item["ean"] == ean:
                return pending_id
        return None

    def put_pending(self, pending_id: str, item: dict[str, Any]) -> None:
        """Create or replace a pending scan."""
        self._data["pending"][pending_id] = item
        self._save()

    def pop_pending(self, pending_id: str) -> dict[str, Any] | None:
        """Remove and return a pending scan."""
        item = self._data["pending"].pop(pending_id, None)
        if item is not None:
            self._save()
        return item
