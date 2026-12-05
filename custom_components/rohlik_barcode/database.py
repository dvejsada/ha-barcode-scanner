"""Built-in and household barcode databases.

Only barcodes and product IDs are kept as data. Names change, so they live in
a separate cache used for display only.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .barcode import BarcodeKind, normalize
from .const import SHOP_DOMAINS, STORAGE_KEY, STORAGE_SAVE_DELAY, STORAGE_VERSION

BUILTIN_PATH = Path(__file__).parent / "data" / "products.json"
BUILTIN_VERSION = 2

# {shop: {ean: product id}}
Builtin = dict[str, dict[str, int]]


@dataclass(frozen=True, slots=True)
class Lookup:
    """Result of looking an EAN up."""

    product_id: int | None = None
    blocked: bool = False


@dataclass(frozen=True, slots=True)
class Mapping:
    """A household mapping, for sharing."""

    shop: str
    ean: str
    product_id: int
    shared: datetime | None


def parse_builtin(data: Any) -> Builtin:
    """Read the built-in list's JSON as {shop: {ean: product id}}.

    Raise ValueError if it is not a valid list of this version: a downloaded
    copy is used only if every row is valid.
    """
    if not isinstance(data, dict) or data.get("version") != BUILTIN_VERSION:
        raise ValueError(f"not a version {BUILTIN_VERSION} product list")
    rows = data.get("products")
    if not isinstance(rows, list):
        raise ValueError("no product rows")
    builtin: Builtin = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("ean"), str):
            raise ValueError("a row without an EAN")
        ean = row["ean"]
        code = normalize(ean)
        if code.kind is not BarcodeKind.EAN or code.ean != ean:
            raise ValueError(f"{ean!r} is not a normalised product EAN")
        shops = row.get("shops")
        if not isinstance(shops, dict) or not shops:
            raise ValueError(f"{ean}: no shops")
        for shop, product_id in shops.items():
            if shop not in SHOP_DOMAINS:
                raise ValueError(f"{ean}: unknown shop {shop!r}")
            if not isinstance(product_id, int) or isinstance(product_id, bool) or product_id <= 0:
                raise ValueError(f"{ean}: product IDs must be positive integers")
            builtin.setdefault(shop, {})[ean] = product_id
    return builtin


def load_builtin(path: Path = BUILTIN_PATH) -> Builtin:
    """Load the bundled built-in list. Blocking I/O."""
    with path.open(encoding="utf-8") as file:
        return parse_builtin(json.load(file))


def _migrate_v1(data: dict[str, Any]) -> dict[str, Any]:
    """Version 1 kept a name in each mapping; move names to the name cache."""
    names: dict[str, dict[str, dict[str, str | None]]] = {}
    mappings: dict[str, dict[str, dict[str, Any]]] = {}
    now = dt_util.utcnow().isoformat()
    for shop, by_ean in (data.get("mappings") or {}).items():
        for ean, mapping in by_ean.items():
            product_id = int(mapping["id"])
            if name := mapping.get("name"):
                names.setdefault(shop, {})[str(product_id)] = {
                    "name": name,
                    # Unknown age: shown until refreshed on next use.
                    "fetched": None,
                }
            mappings.setdefault(shop, {})[ean] = {
                "id": product_id,
                "source": mapping.get("source", "teaching"),
                "created": mapping.get("created") or now,
                "shared": None,
            }
    return {**data, "mappings": mappings, "names": names}


class HouseholdStore(Store[dict[str, Any]]):
    """The household data, migrated from older versions."""

    async def _async_migrate_func(
        self, old_major_version: int, old_minor_version: int, old_data: dict[str, Any]
    ) -> dict[str, Any]:
        data = old_data
        if old_major_version < 2:
            data = _migrate_v1(data)
        return data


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
    """Household mappings, blocks, names and pending scans, over the built-in file."""

    def __init__(self, hass: HomeAssistant, builtin: Builtin) -> None:
        self._store = HouseholdStore(hass, STORAGE_VERSION, STORAGE_KEY)
        self._builtin = builtin
        self._data: dict[str, Any] = {
            "mappings": {},
            "blocked": {},
            "names": {},
            "pending": {},
            "adding_enabled": True,
        }

    async def async_load(self) -> None:
        """Load the household data."""
        if stored := await self._store.async_load():
            self._data = {
                "mappings": stored.get("mappings", {}),
                "blocked": stored.get("blocked", {}),
                "names": stored.get("names", {}),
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
    def builtin(self) -> Builtin:
        """The built-in database."""
        return self._builtin

    @builtin.setter
    def builtin(self, value: Builtin) -> None:
        """Replace the built-in database with a newer copy."""
        self._builtin = value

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
            return Lookup(int(mapping["id"]))
        if ean in self._data["blocked"].get(shop, []):
            return Lookup(blocked=True)
        if (product_id := self._builtin.get(shop, {}).get(ean)) is not None:
            return Lookup(product_id)
        return Lookup()

    def link(self, shop: str, ean: str, product_id: int, source: str) -> None:
        """Save a household mapping (and unblock the EAN). It can be shared again."""
        self._data["mappings"].setdefault(shop, {})[ean] = {
            "id": product_id,
            "source": source,
            "created": dt_util.utcnow().isoformat(),
            "shared": None,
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

    # Sharing

    def mappings(self) -> list[Mapping]:
        """All household mappings, sorted by shop and EAN."""
        return [
            Mapping(shop, ean, int(m["id"]), dt_util.parse_datetime(m.get("shared") or ""))
            for shop in sorted(self._data["mappings"])
            for ean, m in sorted(self._data["mappings"][shop].items())
        ]

    def mark_shared(self, items: list[Mapping], when: datetime) -> None:
        """Record that these mappings were put in a share link."""
        for item in items:
            if mapping := self._data["mappings"].get(item.shop, {}).get(item.ean):
                mapping["shared"] = when.isoformat()
        self._save()

    # Names (display only)

    def name(self, shop: str, product_id: int) -> tuple[str, datetime | None] | None:
        """Return the cached name and when it was fetched, if any."""
        if entry := self._data["names"].get(shop, {}).get(str(product_id)):
            return entry["name"], dt_util.parse_datetime(entry.get("fetched") or "")
        return None

    def set_name(self, shop: str, product_id: int, name: str) -> None:
        """Cache a product's name."""
        if not name:
            return
        self._data["names"].setdefault(shop, {})[str(product_id)] = {
            "name": name,
            "fetched": dt_util.utcnow().isoformat(),
        }
        self._save()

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
