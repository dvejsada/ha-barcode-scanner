"""Processing scans and teaching new products."""

from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
import logging
import secrets
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from .barcode import BarcodeKind, normalize
from .const import (
    ACTION_PREFIX,
    ADD_WINDOW,
    CONF_DEVICES,
    CONF_NOTIFY,
    CONF_OPEN_FOOD_FACTS,
    DOMAIN,
    MAX_CANDIDATES,
    MOBILE_APP_ACTION_EVENT,
    PENDING_EXPIRY,
    REASON_ACCOUNT_UNAVAILABLE,
    RESULT_ADD_FAILED,
    RESULT_ADDED,
    RESULT_EVENT,
    RESULT_IGNORED,
    RESULT_INVALID,
    RESULT_LINKED,
    RESULT_PAUSED,
    RESULT_UNKNOWN,
    RESULT_UNSUPPORTED,
    SCANNER_EVENT,
    SHOP_LANGUAGE,
    SIGNAL_UPDATE,
    SOURCE_ACTION,
    SOURCE_SCAN,
    SOURCE_TEACHING,
)
from .database import BarcodeDatabase, Product
from .openfoodfacts import OpenFoodFacts
from .rohlik import AccountUnavailable, Candidate, RohlikAccount

_LOGGER = logging.getLogger(__name__)

SIGNAL_RESULT = f"{DOMAIN}_result"
SEARCH_CHOICE = "S"

TEXTS = {
    "en": {
        "title": "Unknown product",
        "off": "Open Food Facts",
        "pick_add": "Tap a number to add it, or Search to look it up by name.",
        "pick_link": "Tap a number to remember it, or Search to look it up by name.",
        "none": "No match found. Tap Search and type the product name.",
        "search": "Search",
        "placeholder": "Product name",
    },
    "cs": {
        "title": "Neznámý výrobek",
        "off": "Open Food Facts",
        "pick_add": "Klepněte na číslo pro přidání do košíku, nebo na Hledat a napište název.",
        "pick_link": "Klepněte na číslo pro zapamatování, nebo na Hledat a napište název.",
        "none": "Nic nenalezeno. Klepněte na Hledat a napište název výrobku.",
        "search": "Hledat",
        "placeholder": "Název výrobku",
    },
}


@dataclass(slots=True)
class ScanResult:
    """The outcome of one scan or teaching step."""

    result: str
    barcode: str
    source: str
    ean: str | None = None
    shop: str | None = None
    product_id: int | None = None
    product_name: str | None = None
    quantity: int = 1
    reason: str | None = None

    def as_event_data(self) -> dict[str, Any]:
        """Return the data for the result event."""
        return asdict(self)


class BarcodeManager:
    """Owns the scan queue, the teaching flow and their state."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        database: BarcodeDatabase,
        account: RohlikAccount,
        open_food_facts: OpenFoodFacts,
    ) -> None:
        self.hass = hass
        self.entry = entry
        self.database = database
        self.account = account
        self._off = open_food_facts
        # asyncio.Lock wakes waiters in order, so scans are handled one at a time, in order.
        self._lock = asyncio.Lock()
        self._searching: set[str] = set()
        self.adding_enabled = True

    # Lifecycle

    async def async_start(self) -> None:
        """Listen for scans and notification replies."""
        entry = self.entry
        entry.async_on_unload(self.hass.bus.async_listen(SCANNER_EVENT, self._on_scanner_event))
        entry.async_on_unload(
            self.hass.bus.async_listen(MOBILE_APP_ACTION_EVENT, self._on_notification_action)
        )
        entry.async_on_unload(
            async_track_time_interval(self.hass, self._async_expire, timedelta(hours=1))
        )
        await self._async_expire()

    # Input

    @callback
    def _on_scanner_event(self, event: Event) -> None:
        devices = self.entry.options.get(CONF_DEVICES) or []
        if devices and event.data.get("device_id") not in devices:
            return
        barcode = event.data.get("barcode")
        if isinstance(barcode, str) and barcode:
            self.enqueue(barcode, 1, SOURCE_SCAN)

    @callback
    def enqueue(self, barcode: str, quantity: int, source: str) -> None:
        """Handle a scan; scans are processed one at a time, in order."""
        self.entry.async_create_task(
            self.hass, self._process_in_order(barcode, quantity, source), f"{DOMAIN}_scan"
        )

    async def _process_in_order(self, barcode: str, quantity: int, source: str) -> None:
        async with self._lock:
            try:
                await self._process(barcode, quantity, source)
            except Exception:
                _LOGGER.exception("Processing barcode %r failed", barcode)

    async def _process(self, raw: str, quantity: int, source: str) -> None:
        code = normalize(raw)
        if code.kind is BarcodeKind.INVALID:
            self._fire(ScanResult(RESULT_INVALID, raw, source, quantity=quantity))
            return
        if code.kind is BarcodeKind.UNSUPPORTED:
            _LOGGER.info("Barcode %s is an in-store or restricted code", code.ean)
            self._fire(ScanResult(RESULT_UNSUPPORTED, raw, source, ean=code.ean, quantity=quantity))
            return
        ean = code.ean
        assert ean is not None

        try:
            shop = self.account.shop()
        except AccountUnavailable:
            self._fire(
                ScanResult(
                    RESULT_ADD_FAILED, raw, source, ean=ean, quantity=quantity,
                    reason=REASON_ACCOUNT_UNAVAILABLE,
                )
            )
            return

        found = self.database.lookup(shop, ean)
        result = ScanResult(RESULT_UNKNOWN, raw, source, ean=ean, shop=shop, quantity=quantity)
        if found.blocked:
            result.result = RESULT_IGNORED
        elif found.product is not None:
            result.product_id = found.product.id
            result.product_name = found.product.name
            if not self.adding_enabled:
                result.result = RESULT_PAUSED
            elif (reason := await self.account.add_to_cart(found.product.id, quantity)) is None:
                result.result = RESULT_ADDED
            else:
                result.result = RESULT_ADD_FAILED
                result.reason = reason
        else:
            self._start_teaching(shop, ean, raw, quantity)
        self._fire(result)

    # Teaching

    def _start_teaching(self, shop: str, ean: str, raw: str, quantity: int) -> None:
        now = dt_util.utcnow().isoformat()
        if (pending_id := self.database.find_pending(shop, ean)) is not None:
            item = dict(self.database.pending[pending_id])
            item["quantity"] += quantity
            item["scanned_at"] = now
            self.database.put_pending(pending_id, item)
            self._changed()
            if pending_id not in self._searching:
                self.entry.async_create_task(
                    self.hass, self._async_notify(pending_id), f"{DOMAIN}_notify"
                )
            return

        pending_id = secrets.token_hex(4)
        self.database.put_pending(
            pending_id,
            {
                "shop": shop,
                "ean": ean,
                "barcode": raw,
                "quantity": quantity,
                "scanned_at": now,
                "hint": None,
                "candidates": [],
            },
        )
        self._changed()
        self._start_search(pending_id, None)

    def _start_search(self, pending_id: str, query: str | None) -> None:
        self._searching.add(pending_id)
        self.entry.async_create_task(
            self.hass, self._async_find_candidates(pending_id, query), f"{DOMAIN}_search"
        )

    async def _async_find_candidates(self, pending_id: str, query: str | None) -> None:
        """Find candidates (outside the scan worker) and notify the household."""
        try:
            item = self.database.pending.get(pending_id)
            if item is None:
                return
            hint = item.get("hint")
            if query:
                candidates = await self.account.search(query, limit=MAX_CANDIDATES)
                hint = query
            else:
                candidates, hint = await self._suggest(item["shop"], item["ean"])

            item = self.database.pending.get(pending_id)
            if item is None:  # resolved while searching
                return
            self.database.put_pending(
                pending_id,
                {**item, "hint": hint, "candidates": [c.as_dict() for c in candidates]},
            )
            self._changed()
        finally:
            self._searching.discard(pending_id)
        await self._async_notify(pending_id)

    async def _suggest(self, shop: str, ean: str) -> tuple[list[Candidate], str | None]:
        """Suggest Rohlík products from the Open Food Facts name."""
        if not self.entry.options.get(CONF_OPEN_FOOD_FACTS, True):
            return [], None
        product = await self._off.lookup(ean, SHOP_LANGUAGE.get(shop, "en"))
        if product is None:
            return [], None

        queries = list(dict.fromkeys(q for q in (product.label, product.name, product.brand) if q))
        found: dict[int, Candidate] = {}
        # Favourites rank first: a product scanned at home was probably bought before.
        for candidate in await self.account.search(queries[0], favourite=True, limit=MAX_CANDIDATES):
            found.setdefault(candidate.id, candidate)
        for query in queries:
            if len(found) >= MAX_CANDIDATES:
                break
            for candidate in await self.account.search(query, limit=MAX_CANDIDATES):
                found.setdefault(candidate.id, candidate)
        return list(found.values())[:MAX_CANDIDATES], product.label

    @callback
    def _on_notification_action(self, event: Event) -> None:
        action = event.data.get("action")
        if not isinstance(action, str) or not action.startswith(f"{ACTION_PREFIX}_"):
            return
        parts = action.split("_")
        if len(parts) != 3:
            return
        _, pending_id, choice = parts
        item = self.database.pending.get(pending_id)
        if item is None:
            return  # already resolved or expired

        if choice == SEARCH_CHOICE:
            text = event.data.get("reply_text") or event.data.get("textInput")
            if isinstance(text, str) and text.strip():
                self._start_search(pending_id, text.strip())
            return
        if not choice.isdigit():
            return
        index = int(choice) - 1
        candidates = item.get("candidates") or []
        if not 0 <= index < len(candidates):
            return
        chosen = candidates[index]
        self.entry.async_create_task(
            self.hass,
            self.async_resolve(pending_id, Product(int(chosen["id"]), chosen["name"]), None),
            f"{DOMAIN}_resolve",
        )

    async def async_resolve(
        self, pending_id: str, product: Product, add: bool | None, source: str = SOURCE_TEACHING
    ) -> ScanResult | None:
        """Link a pending scan's EAN to a product, and add it to the cart if due.

        With add=None the product is added only if adding is on and the last scan
        was recent; True/False force the choice (still never in another shop).
        """
        item = self.database.pop_pending(pending_id)
        if item is None:
            return None
        self._changed()
        await self._async_clear_notification(pending_id)

        shop, ean = item["shop"], item["ean"]
        self.database.link(shop, ean, product, source)
        result = ScanResult(
            RESULT_LINKED, item["barcode"], source, ean=ean, shop=shop,
            product_id=product.id, product_name=product.name, quantity=item["quantity"],
        )
        if add is None:
            scanned_at = dt_util.parse_datetime(item["scanned_at"])
            add = (
                self.adding_enabled
                and scanned_at is not None
                and dt_util.utcnow() - scanned_at <= ADD_WINDOW
            )
        if add and self._current_shop() == shop:
            if (reason := await self.account.add_to_cart(product.id, item["quantity"])) is None:
                result.result = RESULT_ADDED
            else:
                result.result = RESULT_ADD_FAILED
                result.reason = reason
        self._fire(result)
        return result

    def _current_shop(self) -> str | None:
        try:
            return self.account.shop()
        except AccountUnavailable:
            return None

    async def _async_expire(self, _now: datetime | None = None) -> None:
        now = dt_util.utcnow()
        for pending_id, item in list(self.database.pending.items()):
            scanned_at = dt_util.parse_datetime(item.get("scanned_at") or "")
            if scanned_at is None or now - scanned_at > PENDING_EXPIRY:
                self.database.pop_pending(pending_id)
                self._changed()
                await self._async_clear_notification(pending_id)

    # Actions

    def shop_or_raise(self) -> str:
        """Return the account's shop for an action, or raise a clear error."""
        try:
            return self.account.shop()
        except AccountUnavailable as err:
            raise HomeAssistantError(f"The Rohlík account is not available: {err}") from err

    @staticmethod
    def ean_or_raise(barcode: str) -> str:
        """Return the normalised EAN for an action, or raise a clear error."""
        code = normalize(barcode)
        if code.kind is not BarcodeKind.EAN or code.ean is None:
            raise ServiceValidationError(f"{barcode!r} is not a supported product barcode")
        return code.ean

    async def async_link(self, barcode: str, product_id: int, add: bool) -> ScanResult:
        """The link action: map a barcode to a product ID."""
        ean = self.ean_or_raise(barcode)
        shop = self.shop_or_raise()
        if (pending_id := self.database.find_pending(shop, ean)) is not None:
            item = self.database.pending[pending_id]
            name = next(
                (c["name"] for c in item.get("candidates", []) if int(c["id"]) == product_id), ""
            )
            result = await self.async_resolve(pending_id, Product(product_id, name), add, SOURCE_ACTION)
            if result is not None:
                return result

        product = Product(product_id, "")
        self.database.link(shop, ean, product, SOURCE_ACTION)
        result = ScanResult(RESULT_LINKED, barcode, SOURCE_ACTION, ean=ean, shop=shop, product_id=product_id)
        if add:
            if (reason := await self.account.add_to_cart(product_id, 1)) is None:
                result.result = RESULT_ADDED
            else:
                result.result = RESULT_ADD_FAILED
                result.reason = reason
        self._fire(result)
        return result

    async def async_block(self, barcode: str) -> None:
        """The block action: ignore a barcode from now on."""
        ean = self.ean_or_raise(barcode)
        shop = self.shop_or_raise()
        self.database.block(shop, ean)
        if (pending_id := self.database.find_pending(shop, ean)) is not None:
            self.database.pop_pending(pending_id)
            self._changed()
            await self._async_clear_notification(pending_id)

    def unlink(self, barcode: str) -> bool:
        """The unlink action: remove a household mapping or block."""
        ean = self.ean_or_raise(barcode)
        return self.database.unlink(self.shop_or_raise(), ean)

    # Notifications

    def _texts(self) -> dict[str, str]:
        return TEXTS["cs" if (self.hass.config.language or "").startswith("cs") else "en"]

    def _targets(self) -> list[str]:
        return [t.removeprefix("notify.") for t in self.entry.options.get(CONF_NOTIFY) or []]

    async def _async_notify(self, pending_id: str) -> None:
        item = self.database.pending.get(pending_id)
        targets = self._targets()
        if item is None or not targets:
            return
        texts = self._texts()
        title = texts["title"] + (f" (×{item['quantity']})" if item["quantity"] > 1 else "")
        header = item["ean"] + (f" · {item['hint']}" if item.get("hint") else "")
        candidates = item.get("candidates") or []
        lines = [header]
        for number, c in enumerate(candidates, start=1):
            lines.append(" · ".join(p for p in (f"{number}. {c['name']}", c["amount"], c["price"]) if p))
        if candidates:
            lines.append(texts["pick_add"] if self.adding_enabled else texts["pick_link"])
        else:
            lines.append(texts["none"])

        actions: list[dict[str, str]] = [
            {"action": f"{ACTION_PREFIX}_{pending_id}_{n}", "title": str(n)}
            for n in range(1, len(candidates) + 1)
        ]
        actions.append(
            {
                "action": f"{ACTION_PREFIX}_{pending_id}_{SEARCH_CHOICE}",
                "title": texts["search"],
                "behavior": "textInput",
                "textInputButtonTitle": texts["search"],
                "textInputPlaceholder": texts["placeholder"],
            }
        )
        await self._async_send(
            {
                "title": title,
                "message": "\n".join(lines),
                "data": {"tag": self._tag(pending_id), "actions": actions},
            }
        )

    async def _async_clear_notification(self, pending_id: str) -> None:
        if self._targets():
            await self._async_send(
                {"message": "clear_notification", "data": {"tag": self._tag(pending_id)}}
            )

    async def _async_send(self, data: dict[str, Any]) -> None:
        for target in self._targets():
            try:
                await self.hass.services.async_call("notify", target, data, blocking=True)
            except HomeAssistantError as err:
                _LOGGER.warning("Sending a notification with notify.%s failed: %s", target, err)

    @staticmethod
    def _tag(pending_id: str) -> str:
        return f"{DOMAIN}_{pending_id}"

    # Results

    @callback
    def _changed(self) -> None:
        async_dispatcher_send(self.hass, SIGNAL_UPDATE)

    @callback
    def _fire(self, result: ScanResult) -> None:
        _LOGGER.debug("Scan result: %s", result)
        self.hass.bus.async_fire(RESULT_EVENT, result.as_event_data())
        async_dispatcher_send(self.hass, SIGNAL_RESULT, result)
