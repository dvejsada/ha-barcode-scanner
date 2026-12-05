"""Processing scans and teaching new products."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
import logging
import secrets
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.util import dt as dt_util

from .barcode import BarcodeKind, normalize
from .const import (
    ACTION_PREFIX,
    ADD_WINDOW,
    BUILTIN_UPDATE_INTERVAL,
    CONF_DEVICES,
    CONF_GITHUB_TOKEN,
    CONF_NOTIFY,
    CONF_OPEN_FOOD_FACTS,
    CONF_SHARE_AUTOMATICALLY,
    CONF_UPDATE_LIST,
    DOMAIN,
    MAX_CANDIDATES,
    MAX_QUANTITY,
    MAX_REPLY_LENGTH,
    MOBILE_APP_ACTION_EVENT,
    NAME_WAIT,
    PENDING_EXPIRY,
    REASON_ACCOUNT_UNAVAILABLE,
    REASON_TIMEOUT,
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
    SHARE_DELAY,
    SHARE_LABEL,
    SHARE_MAX_BATCHES,
    SHARE_NOTIFICATION_ID,
    SHOP_LANGUAGE,
    SIGNAL_UPDATE,
    SOURCE_ACTION,
    SOURCE_SCAN,
    SOURCE_TEACHING,
)
from .builtin import BuiltinUpdater
from .database import BarcodeDatabase
from .github import GitHubError, async_create_issue
from .names import ProductNames
from .openfoodfacts import OpenFoodFacts
from .rohlik import AccountUnavailable, Candidate, RohlikAccount
from .share import ShareBatch, select

_LOGGER = logging.getLogger(__name__)

SIGNAL_RESULT = f"{DOMAIN}_result"
SEARCH_CHOICE = "S"

TEXTS = {
    "en": {
        "title": "Unknown product",
        "pick_add": "Tap a number to add it, or Search to look it up by name.",
        "pick_link": "Tap a number to remember it, or Search to look it up by name.",
        "none": "No match found. Tap Search and type the product name.",
        "search_failed": "The search failed. Try again.",
        "search": "Search",
        "placeholder": "Product name",
        "added": "Added to the cart",
        "linked": "Remembered, not added to the cart",
        "add_failed": "Remembered, but it could not be added to the cart",
        "add_timeout": "Remembered; adding it took too long, check the cart",
        "share_title": "Share taught products",
        "share_intro": (
            "Products your household taught, ready to share with everyone: {count}. "
            "The link opens a public GitHub issue under your GitHub account, with only "
            "their barcodes and product numbers. Delete any line you don't want to share, "
            "or that is a substitute rather than the exact product, then send it. "
            "Open the link in a browser."
        ),
        "share_link": "Open the pre-filled issue",
        "share_more": "More remain: {count}. Press the button again for the next batch.",
        "share_none": (
            "Nothing new to share: every product your household taught is in the "
            "built-in list, or was shared in the last 60 days."
        ),
        "share_sent": (
            "Shared with everyone: {count}, in [issue #{number}]({url}) under your GitHub "
            "account. A bot checks each product there; once accepted, everyone gets them "
            "within a day."
        ),
        "share_auth_failed": (
            "GitHub refused the token, so nothing was shared. Check the token in the "
            "options of Rohlík Barcode: it needs permission to create issues in "
            "dvejsada/ha-barcode-scanner."
        ),
        "share_failed": "Sharing on GitHub failed ({error}). It is tried again later.",
    },
    "cs": {
        "title": "Neznámý výrobek",
        "pick_add": "Klepněte na číslo pro přidání do košíku, nebo na Hledat a napište název.",
        "pick_link": "Klepněte na číslo pro zapamatování, nebo na Hledat a napište název.",
        "none": "Nic nenalezeno. Klepněte na Hledat a napište název výrobku.",
        "search_failed": "Hledání se nepovedlo. Zkuste to znovu.",
        "search": "Hledat",
        "placeholder": "Název výrobku",
        "added": "Přidáno do košíku",
        "linked": "Zapamatováno, do košíku nepřidáno",
        "add_failed": "Zapamatováno, ale do košíku se přidat nepodařilo",
        "add_timeout": "Zapamatováno; přidání trvalo příliš dlouho, zkontrolujte košík",
        "share_title": "Sdílet naučené výrobky",
        "share_intro": (
            "Výrobky, které se vaše domácnost naučila, připravené ke sdílení se všemi: "
            "{count}. Odkaz otevře veřejné hlášení (issue) na GitHubu pod vaším účtem, "
            "jen s jejich čárovými kódy a čísly výrobků. Smažte řádky, které sdílet "
            "nechcete nebo které jsou náhradou, ne přesně tímto výrobkem, a odešlete. "
            "Odkaz otevřete v prohlížeči."
        ),
        "share_link": "Otevřít předvyplněné hlášení",
        "share_more": "Zbývá dalších: {count}. Pro další dávku stiskněte tlačítko znovu.",
        "share_none": (
            "Není co sdílet: všechny výrobky, které se domácnost naučila, už jsou "
            "ve vestavěném seznamu, nebo byly sdíleny za posledních 60 dní."
        ),
        "share_sent": (
            "Sdíleno se všemi: {count}, v [hlášení #{number}]({url}) pod vaším účtem na "
            "GitHubu. Robot tam každý výrobek zkontroluje; po přijetí je do druhého dne "
            "dostanou všichni."
        ),
        "share_auth_failed": (
            "GitHub token odmítl, nic se nesdílelo. Zkontrolujte token v možnostech "
            "Rohlík Barcode: musí smět zakládat hlášení (issues) v "
            "dvejsada/ha-barcode-scanner."
        ),
        "share_failed": "Sdílení na GitHubu se nepovedlo ({error}). Zkusí se to znovu později.",
    },
}


def _escape(text: str) -> str:
    """Escape Markdown and HTML in a shop's product name."""
    return "".join(f"\\{c}" if c in "\\`*_[]()<>#|!" else c for c in text)


@dataclass(slots=True)
class ScanResult:
    """The outcome of one scan or teaching step."""

    result: str
    barcode: str | None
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
    """Owns the scan order, the teaching flow and their state."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        database: BarcodeDatabase,
        account: RohlikAccount,
        open_food_facts: OpenFoodFacts,
        names: ProductNames,
        builtin_updater: BuiltinUpdater,
    ) -> None:
        self.hass = hass
        self.entry = entry
        self.database = database
        self.account = account
        self._off = open_food_facts
        self.names = names
        # asyncio.Lock wakes waiters in order, so scans are handled one at a time, in order.
        self._lock = asyncio.Lock()
        # Latest search per pending scan; an older search finishing later is discarded.
        self._search_generation: dict[str, int] = {}
        # Notifications are sent one at a time, so a question still being sent
        # can't arrive after the outcome that replaces it.
        self._notify_lock = asyncio.Lock()
        self._builtin_updater = builtin_updater
        # One share at a time, so two never put the same products in two issues.
        self._share_lock = asyncio.Lock()
        self._cancel_share: Callable[[], None] | None = None

    @property
    def adding_enabled(self) -> bool:
        """Whether scans add products to the cart."""
        return self.database.adding_enabled

    @adding_enabled.setter
    def adding_enabled(self, value: bool) -> None:
        self.database.adding_enabled = value

    # Lifecycle

    async def async_start(self) -> None:
        """Listen for scans and notification replies; resume interrupted work."""
        entry = self.entry
        entry.async_on_unload(self.hass.bus.async_listen(SCANNER_EVENT, self._on_scanner_event))
        entry.async_on_unload(
            self.hass.bus.async_listen(MOBILE_APP_ACTION_EVENT, self._on_notification_action)
        )
        entry.async_on_unload(
            async_track_time_interval(self.hass, self._async_expire, timedelta(hours=1))
        )
        entry.async_create_task(self.hass, self._async_expire(), f"{DOMAIN}_expire")
        entry.async_on_unload(
            async_track_time_interval(self.hass, self._async_daily, BUILTIN_UPDATE_INTERVAL)
        )
        entry.async_on_unload(self._cancel_scheduled_share)
        entry.async_create_background_task(self.hass, self._async_daily(), f"{DOMAIN}_daily")
        # A restart during the first search left no notification: search again.
        for pending_id, item in list(self.database.pending.items()):
            if not item.get("searched"):
                self._start_search(pending_id, None)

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
        # Add to cart is judged when the scan arrives, not when its turn comes.
        adding = self.adding_enabled
        self.entry.async_create_task(
            self.hass, self._process_in_order(barcode, quantity, source, adding), f"{DOMAIN}_scan"
        )

    async def _process_in_order(self, barcode: str, quantity: int, source: str, adding: bool) -> None:
        async with self._lock:
            try:
                await self._process(barcode, quantity, source, adding)
            except Exception:
                _LOGGER.exception("Processing a barcode failed")

    async def _process(self, raw: str, quantity: int, source: str, adding: bool) -> None:
        code = normalize(raw)
        if code.kind is BarcodeKind.INVALID:
            # Not a product barcode, and possibly private (a Wi-Fi QR code, say):
            # its content is not passed on.
            self._fire(ScanResult(RESULT_INVALID, None, source, quantity=quantity))
            return
        ean = code.ean
        assert ean is not None
        if code.kind is BarcodeKind.UNSUPPORTED:
            _LOGGER.info("Barcode %s is an in-store or restricted code", ean)
            self._fire(ScanResult(RESULT_UNSUPPORTED, ean, source, ean=ean, quantity=quantity))
            return

        try:
            shop = self.account.shop()
        except AccountUnavailable:
            self._fire(
                ScanResult(
                    RESULT_ADD_FAILED, ean, source, ean=ean, quantity=quantity,
                    reason=REASON_ACCOUNT_UNAVAILABLE,
                )
            )
            return

        found = self.database.lookup(shop, ean)
        result = ScanResult(RESULT_UNKNOWN, ean, source, ean=ean, shop=shop, quantity=quantity)
        if found.blocked:
            result.result = RESULT_IGNORED
        elif (product_id := found.product_id) is not None:
            result.product_id = product_id
            # A missing name is fetched while the product is added, never before.
            name_task = self._start_name(shop, product_id)
            if not adding:
                result.result = RESULT_PAUSED
            elif (reason := await self.account.add_to_cart(product_id, quantity)) is None:
                result.result = RESULT_ADDED
            else:
                result.result = RESULT_ADD_FAILED
                result.reason = reason
            result.product_name = await self._async_name(shop, product_id, name_task)
        else:
            self._start_teaching(shop, ean, quantity, adding)
        self._fire(result)

    # Names

    def _start_name(self, shop: str, product_id: int) -> asyncio.Task[str | None] | None:
        """Start fetching a name that isn't cached; refresh an old one in the background."""
        if self.names.cached(shop, product_id) is None:
            return self.names.fetch(shop, product_id)
        self.names.refresh_if_stale(shop, product_id)
        return None

    async def _async_name(
        self, shop: str, product_id: int, task: asyncio.Task[str | None] | None
    ) -> str | None:
        """The name for a result: wait briefly for a fetch started earlier."""
        if task is not None:
            # Still inside the scan lock, so results keep their order: wait briefly.
            await asyncio.wait({task}, timeout=NAME_WAIT)
        return self.names.cached(shop, product_id)

    # Teaching

    def _start_teaching(self, shop: str, ean: str, quantity: int, adding: bool) -> None:
        now = dt_util.utcnow()
        if (pending_id := self.database.find_pending(shop, ean)) is not None:
            item = dict(self.database.pending[pending_id])
            previous = dt_util.parse_datetime(item["scanned_at"])
            if previous is not None and now - previous <= ADD_WINDOW:
                quantity += item["quantity"]
            # Otherwise the earlier scans may already be in an ordered cart: start over.
            item["quantity"] = min(quantity, MAX_QUANTITY)
            item["scanned_at"] = now.isoformat()
            item["adding"] = adding
            self.database.put_pending(pending_id, item)
            self._changed()
            if item.get("searched"):
                self.entry.async_create_task(
                    self.hass, self._async_notify(pending_id), f"{DOMAIN}_notify"
                )
            else:
                # The first search failed (or is still running): search again.
                self._start_search(pending_id, None)
            return

        pending_id = secrets.token_hex(8)
        self.database.put_pending(
            pending_id,
            {
                "shop": shop,
                "ean": ean,
                "quantity": min(quantity, MAX_QUANTITY),
                "scanned_at": now.isoformat(),
                # Whether the scan happened with Add to cart on.
                "adding": adding,
                "searched": False,
                "hint": None,
                "candidates": [],
            },
        )
        self._changed()
        self._start_search(pending_id, None)

    def _start_search(self, pending_id: str, query: str | None) -> None:
        generation = self._search_generation.get(pending_id, 0) + 1
        self._search_generation[pending_id] = generation
        self.entry.async_create_task(
            self.hass,
            self._async_find_candidates(pending_id, query, generation),
            f"{DOMAIN}_search",
        )

    async def _async_find_candidates(
        self, pending_id: str, query: str | None, generation: int
    ) -> None:
        """Find candidates (outside the scan order) and notify the household."""
        item = self.database.pending.get(pending_id)
        if item is None or await self._async_drop_if_shop_changed(pending_id):
            return
        failed = False
        try:
            if query:
                found = await self.account.search(query, limit=MAX_CANDIDATES)
                failed = found is None
                candidates, hint = (found or []), query
            else:
                candidates, hint, failed = await self._suggest(item["shop"], item["ean"])
        except Exception:
            _LOGGER.exception("Finding products for %s failed", item["ean"])
            candidates, hint, failed = [], None, True

        if self._search_generation.get(pending_id) != generation:
            return  # a newer search was started
        item = self.database.pending.get(pending_id)
        if item is None:
            return  # resolved while searching
        if await self._async_drop_if_shop_changed(pending_id):
            return  # the candidates may be from the other shop
        updated = dict(item)
        if not failed:
            # A failed search keeps the earlier candidates, and a failed first
            # search is tried again on the next scan or start.
            updated["searched"] = True
            updated["hint"] = hint
            updated["candidates"] = [c.as_dict() for c in candidates]
        self.database.put_pending(pending_id, updated)
        self._changed()
        await self._async_notify(pending_id, search_failed=failed)

    async def _suggest(
        self, shop: str, ean: str
    ) -> tuple[list[Candidate], str | None, bool]:
        """Suggest Rohlík products from the Open Food Facts name.

        Return the candidates, the hint shown to the household, and whether every
        Rohlík search failed (as opposed to finding nothing).
        """
        if not self.entry.options.get(CONF_OPEN_FOOD_FACTS, True):
            return [], None, False
        product = await self._off.lookup(ean, SHOP_LANGUAGE.get(shop, "en"))
        if product is None:
            return [], None, False

        queries = list(dict.fromkeys(q for q in (product.label, product.name, product.brand) if q))
        found: dict[int, Candidate] = {}
        answered = False
        # Favourites rank first: a product scanned at home was probably bought before.
        favourites = await self.account.search(queries[0], favourite=True, limit=MAX_CANDIDATES)
        answered |= favourites is not None
        for candidate in favourites or []:
            found.setdefault(candidate.id, candidate)
        for query in queries:
            if len(found) >= MAX_CANDIDATES:
                break
            results = await self.account.search(query, limit=MAX_CANDIDATES)
            answered |= results is not None
            for candidate in results or []:
                found.setdefault(candidate.id, candidate)
        return list(found.values())[:MAX_CANDIDATES], product.label, not answered

    async def _async_drop_if_shop_changed(self, pending_id: str) -> bool:
        """Drop a pending scan whose account now shops elsewhere; True if dropped.

        Its candidates and any new search would be for the other shop, and its
        product IDs mean something else there (or nothing).
        """
        item = self.database.pending.get(pending_id)
        shop = self._current_shop()
        if item is None or shop is None or shop == item["shop"]:
            return False
        _LOGGER.info("Dropping the pending scan of %s: the account now shops in %s", item["ean"], shop)
        self.database.pop_pending(pending_id)
        self._search_generation.pop(pending_id, None)
        self._changed()
        await self._async_clear_notification(pending_id)
        return True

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
            if isinstance(text, str) and (text := text.strip()[:MAX_REPLY_LENGTH]):
                self._start_search(pending_id, text)
            return
        # The choice is a product ID, accepted only if it is one of the candidates
        # stored now: a tap on an outdated list can only pick a product still offered.
        chosen = next(
            (c for c in item.get("candidates") or [] if str(c["id"]) == choice), None
        )
        if chosen is None:
            return
        self.entry.async_create_task(
            self.hass,
            self.async_resolve(pending_id, int(chosen["id"]), chosen["name"], None),
            f"{DOMAIN}_resolve",
        )

    async def async_resolve(
        self,
        pending_id: str,
        product_id: int,
        name: str | None,
        add: bool | None,
        source: str = SOURCE_TEACHING,
    ) -> ScanResult | None:
        """Link a pending scan's EAN to a product, and add it to the cart if due.

        With add=None the product is added only if the scan was made with Add to
        cart on, it is still on, and the scan was recent; True/False force the
        choice. It is never added in a shop other than the scan's.
        """
        item = self.database.pop_pending(pending_id)
        if item is None:
            return None
        self._search_generation.pop(pending_id, None)
        shop, ean = item["shop"], item["ean"]
        # Saved before anything is awaited, so a scan or reload meanwhile sees it.
        self.database.link(shop, ean, product_id, source)
        self.names.remember(shop, product_id, name)
        self._changed()
        self._schedule_share()

        result = ScanResult(
            RESULT_LINKED, ean, source, ean=ean, shop=shop, product_id=product_id,
            quantity=item["quantity"],
        )
        name_task = self._start_name(shop, product_id)
        if add is None:
            scanned_at = dt_util.parse_datetime(item["scanned_at"])
            add = (
                item.get("adding", True)
                and self.adding_enabled
                and scanned_at is not None
                and dt_util.utcnow() - scanned_at <= ADD_WINDOW
            )
        if add and self._current_shop() == shop:
            if (reason := await self.account.add_to_cart(product_id, item["quantity"])) is None:
                result.result = RESULT_ADDED
            else:
                result.result = RESULT_ADD_FAILED
                result.reason = reason
        result.product_name = await self._async_name(shop, product_id, name_task)
        self._fire(result)
        await self._async_notify_outcome(pending_id, result)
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
                self._search_generation.pop(pending_id, None)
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
                (c["name"] for c in item.get("candidates", []) if int(c["id"]) == product_id), None
            )
            result = await self.async_resolve(pending_id, product_id, name, add, SOURCE_ACTION)
            if result is not None:
                return result

        self.database.link(shop, ean, product_id, SOURCE_ACTION)
        self._schedule_share()
        result = ScanResult(RESULT_LINKED, ean, SOURCE_ACTION, ean=ean, shop=shop, product_id=product_id)
        name_task = self._start_name(shop, product_id)
        if add:
            if (reason := await self.account.add_to_cart(product_id, 1)) is None:
                result.result = RESULT_ADDED
            else:
                result.result = RESULT_ADD_FAILED
                result.reason = reason
        result.product_name = await self._async_name(shop, product_id, name_task)
        self._fire(result)
        return result

    async def async_block(self, barcode: str) -> None:
        """The block action: ignore a barcode from now on."""
        ean = self.ean_or_raise(barcode)
        shop = self.shop_or_raise()
        self.database.block(shop, ean)
        if (pending_id := self.database.find_pending(shop, ean)) is not None:
            self.database.pop_pending(pending_id)
            self._search_generation.pop(pending_id, None)
            self._changed()
            await self._async_clear_notification(pending_id)

    def unlink(self, barcode: str) -> bool:
        """The unlink action: remove a household mapping or block."""
        ean = self.ean_or_raise(barcode)
        return self.database.unlink(self.shop_or_raise(), ean)

    # Sharing

    def share(
        self,
        *,
        include_conflicts: bool = False,
        include_shared: bool = False,
        exclude: list[str] | None = None,
        mark: bool = True,
    ) -> ShareBatch:
        """Choose the next taught products to share and (unless mark=False) mark them shared."""
        now = dt_util.utcnow()
        excluded = {self.ean_or_raise(barcode) for barcode in exclude or []}
        batch = select(
            self.database.mappings(),
            self.database.builtin,
            now,
            include_conflicts=include_conflicts,
            include_shared=include_shared,
            exclude=excluded,
        )
        if batch.items and mark:
            self.database.mark_shared(batch.items, now)
        return batch

    def share_products(self, batch: ShareBatch) -> list[dict[str, Any]]:
        """The batch for an action response, with cached names for review."""
        return [
            {
                "shop": m.shop,
                "barcode": m.ean,
                "product_id": m.product_id,
                "name": self.names.cached(m.shop, m.product_id),
            }
            for m in batch.items
        ]

    def async_share_notification(self) -> ShareBatch:
        """The Share button: a persistent notification with the link and the list.

        Each batch gets its own notification, so the next press never replaces a
        link that wasn't sent yet.
        """
        texts = self._texts()
        batch = self.share()
        notification_id = SHARE_NOTIFICATION_ID
        if not batch.items:
            message = texts["share_none"]
        else:
            lines = [
                texts["share_intro"].format(count=len(batch.items)),
                "",
                f"[{texts['share_link']}]({batch.url})",
                "",
            ]
            lines += [
                f"- {m.shop} {m.ean} → {m.product_id}"
                + (f": {_escape(name)}" if (name := self.names.cached(m.shop, m.product_id)) else "")
                for m in batch.items
            ]
            if batch.remaining:
                lines += ["", texts["share_more"].format(count=batch.remaining)]
            message = "\n".join(lines)
            notification_id = f"{SHARE_NOTIFICATION_ID}_{batch.items[0].shop}_{batch.items[0].ean}"
        persistent_notification.async_create(
            self.hass, message, title=texts["share_title"], notification_id=notification_id
        )
        return batch

    async def async_share_button(self) -> None:
        """The Share button: send the issue with the token if there is one, else show a link."""
        if self._token():
            await self.async_share_github(manual=True)
        else:
            self.async_share_notification()

    def _token(self) -> str | None:
        return (self.entry.options.get(CONF_GITHUB_TOKEN) or "").strip() or None

    @property
    def auto_share(self) -> bool:
        """Whether taught products are shared on GitHub automatically."""
        return bool(self._token() and self.entry.options.get(CONF_SHARE_AUTOMATICALLY))

    @callback
    def _schedule_share(self) -> None:
        """Share automatically a while after the last product was taught."""
        if not self.auto_share:
            return
        self._cancel_scheduled_share()
        self._cancel_share = async_call_later(self.hass, SHARE_DELAY, self._on_share_timer)

    @callback
    def _cancel_scheduled_share(self) -> None:
        if self._cancel_share is not None:
            self._cancel_share()
            self._cancel_share = None

    @callback
    def _on_share_timer(self, _now: datetime) -> None:
        self._cancel_share = None
        self.entry.async_create_background_task(
            self.hass, self.async_share_github(manual=False), f"{DOMAIN}_share"
        )

    async def async_share_github(self, *, manual: bool) -> list[int]:
        """Create issues with the products not shared yet. Return their numbers.

        Products are marked shared only once GitHub created the issue, so a
        failed share is tried again with the next product taught, or the next day.
        A press of the button reports in a notification; an automatic share only
        when it fails.
        """
        if (token := self._token()) is None:
            return []
        texts = self._texts()
        created: list[int] = []
        async with self._share_lock:
            for _ in range(SHARE_MAX_BATCHES):
                batch = self.share(mark=False)
                if not batch.items:
                    break
                try:
                    issue = await async_create_issue(
                        self.hass, token, batch.title, batch.body, [SHARE_LABEL]
                    )
                except GitHubError as err:
                    _LOGGER.warning("Sharing taught products on GitHub failed: %s", err)
                    message = (
                        texts["share_auth_failed"]
                        if err.auth
                        else texts["share_failed"].format(error=err)
                    )
                    persistent_notification.async_create(
                        self.hass,
                        message,
                        title=texts["share_title"],
                        notification_id=f"{SHARE_NOTIFICATION_ID}_failed",
                    )
                    return created
                self.database.mark_shared(batch.items, dt_util.utcnow())
                created.append(issue.number)
                persistent_notification.async_dismiss(self.hass, f"{SHARE_NOTIFICATION_ID}_failed")
                if manual:
                    persistent_notification.async_create(
                        self.hass,
                        texts["share_sent"].format(
                            count=len(batch.items), number=issue.number, url=issue.url
                        ),
                        title=texts["share_title"],
                        notification_id=f"{SHARE_NOTIFICATION_ID}_{issue.number}",
                    )
                else:
                    _LOGGER.info(
                        "Shared %s taught products in issue #%s", len(batch.items), issue.number
                    )
            if manual and not created:
                persistent_notification.async_create(
                    self.hass, texts["share_none"], title=texts["share_title"],
                    notification_id=SHARE_NOTIFICATION_ID,
                )
        return created

    async def _async_daily(self, _now: datetime | None = None) -> None:
        """Download the latest built-in list, and share what an earlier attempt left."""
        if self.entry.options.get(CONF_UPDATE_LIST, True):
            if await self._builtin_updater.async_update():
                self._changed()
        if self.auto_share:
            await self.async_share_github(manual=False)

    # Notifications

    def _texts(self) -> dict[str, str]:
        return TEXTS["cs" if (self.hass.config.language or "").startswith("cs") else "en"]

    def _targets(self) -> list[str]:
        return [t.removeprefix("notify.") for t in self.entry.options.get(CONF_NOTIFY) or []]

    async def _async_notify(self, pending_id: str, *, search_failed: bool = False) -> None:
        item = self.database.pending.get(pending_id)
        if item is None or not self._targets():
            return
        texts = self._texts()
        title = texts["title"] + (f" (×{item['quantity']})" if item["quantity"] > 1 else "")
        header = item["ean"] + (f" · {item['hint']}" if item.get("hint") else "")
        candidates = item.get("candidates") or []
        lines = [header]
        for number, c in enumerate(candidates, start=1):
            lines.append(" · ".join(p for p in (f"{number}. {c['name']}", c["amount"], c["price"]) if p))
        if search_failed:
            lines.append(texts["search_failed"])
        elif candidates:
            lines.append(texts["pick_add"] if item.get("adding", True) else texts["pick_link"])
        else:
            lines.append(texts["none"])

        actions: list[dict[str, str]] = [
            {"action": f"{ACTION_PREFIX}_{pending_id}_{c['id']}", "title": str(number)}
            for number, c in enumerate(candidates, start=1)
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
        message = {
            "title": title,
            "message": "\n".join(lines),
            "data": {"tag": self._tag(pending_id), "actions": actions},
        }
        async with self._notify_lock:
            # Answered while waiting: don't put the question back on the phones.
            if pending_id in self.database.pending:
                await self._async_send(self._targets(), message)

    async def _async_notify_outcome(self, pending_id: str, result: ScanResult) -> None:
        """Replace the question with what happened (same tag on the Companion app).

        Other notify services can't replace a message, so they only get the question.
        """
        if not (targets := self._mobile_targets()):
            return
        name = result.product_name or f"#{result.product_id}"
        quantity = f" (×{result.quantity})" if result.quantity > 1 else ""
        title = self._texts()[
            "add_timeout" if result.reason == REASON_TIMEOUT else result.result
        ]
        async with self._notify_lock:
            await self._async_send(
                targets,
                {"title": title, "message": f"{name}{quantity}", "data": {"tag": self._tag(pending_id)}},
            )

    async def _async_clear_notification(self, pending_id: str) -> None:
        # clear_notification is a Companion app command; other notify services
        # would show it as text.
        if targets := self._mobile_targets():
            async with self._notify_lock:
                await self._async_send(
                    targets, {"message": "clear_notification", "data": {"tag": self._tag(pending_id)}}
                )

    def _mobile_targets(self) -> list[str]:
        return [t for t in self._targets() if t.startswith("mobile_app_")]

    async def _async_send(self, targets: list[str], data: dict[str, Any]) -> None:
        for target in targets:
            try:
                await self.hass.services.async_call("notify", target, data, blocking=True)
            except Exception as err:  # noqa: BLE001 - a broken target must not stop the flow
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
