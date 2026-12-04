"""Access to the linked HA-RohlikCZ account, only through its actions."""

from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import issue_registry as ir

from .const import (
    CONF_ROHLIK_ENTRY_ID,
    CONF_ROHLIK_UNIQUE_ID,
    DEFAULT_SHOP,
    DOMAIN,
    ISSUE_ACCOUNT_MISSING,
    REASON_ACCOUNT_UNAVAILABLE,
    REASON_ERROR,
    REASON_REFUSED,
    REASON_TIMEOUT,
    ROHLIK_CONF_SITE,
    ROHLIK_DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

# HA-RohlikCZ refreshes the whole account before add_to_cart returns.
ADD_TIMEOUT = 60
SEARCH_TIMEOUT = 30


@dataclass(frozen=True, slots=True)
class Candidate:
    """A product offered while teaching an unknown barcode."""

    id: int
    name: str
    amount: str = ""
    price: str = ""

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable dict."""
        return asdict(self)


class AccountUnavailable(Exception):
    """The linked HA-RohlikCZ account cannot be used right now."""


class RohlikAccount:
    """The HA-RohlikCZ account this integration adds products to."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self._hass = hass
        self._entry = entry

    def _resolve(self, *, loaded: bool = True) -> ConfigEntry:
        """Return the linked HA-RohlikCZ entry, re-linking a re-added account.

        Raises AccountUnavailable if the account is gone, or (with loaded=True)
        not loaded.
        """
        hass = self._hass
        rohlik_entry = hass.config_entries.async_get_entry(self._entry.data[CONF_ROHLIK_ENTRY_ID])
        if rohlik_entry is None or rohlik_entry.domain != ROHLIK_DOMAIN:
            rohlik_entry = self._find_by_unique_id()
        if rohlik_entry is None:
            ir.async_create_issue(
                hass,
                DOMAIN,
                ISSUE_ACCOUNT_MISSING,
                is_fixable=False,
                severity=ir.IssueSeverity.ERROR,
                translation_key=ISSUE_ACCOUNT_MISSING,
            )
            raise AccountUnavailable("linked Rohlík account was removed")
        ir.async_delete_issue(hass, DOMAIN, ISSUE_ACCOUNT_MISSING)
        if loaded and rohlik_entry.state is not ConfigEntryState.LOADED:
            raise AccountUnavailable(f"Rohlík account is {rohlik_entry.state.value}")
        return rohlik_entry

    def _find_by_unique_id(self) -> ConfigEntry | None:
        unique_id = self._entry.data.get(CONF_ROHLIK_UNIQUE_ID)
        if unique_id is None:
            return None
        for candidate in self._hass.config_entries.async_entries(ROHLIK_DOMAIN):
            if candidate.unique_id == unique_id:
                _LOGGER.info("Re-linking to the re-added Rohlík account %s", candidate.title)
                self._hass.config_entries.async_update_entry(
                    self._entry,
                    data={**self._entry.data, CONF_ROHLIK_ENTRY_ID: candidate.entry_id},
                )
                return candidate
        return None

    def shop(self) -> str:
        """Return the account's shop code, read now (it can be reconfigured).

        Works while the account is not loaded. Raises AccountUnavailable if the
        account is gone.
        """
        # Only the shop key is read; the rest of the entry holds credentials.
        return self._resolve(loaded=False).data.get(ROHLIK_CONF_SITE) or DEFAULT_SHOP

    async def add_to_cart(self, product_id: int, quantity: int) -> str | None:
        """Add a product. Return None on success, otherwise a failure reason."""
        try:
            entry_id = self._resolve().entry_id
            async with asyncio.timeout(ADD_TIMEOUT):
                response = await self._hass.services.async_call(
                    ROHLIK_DOMAIN,
                    "add_to_cart",
                    {"config_entry_id": entry_id, "product_id": product_id, "quantity": quantity},
                    blocking=True,
                    return_response=True,
                )
        except AccountUnavailable as err:
            _LOGGER.warning("Cannot add product %s: %s", product_id, err)
            return REASON_ACCOUNT_UNAVAILABLE
        except ServiceValidationError as err:
            # Also covers the action not being registered yet (ServiceNotFound).
            _LOGGER.warning("Cannot add product %s: %s", product_id, err)
            return REASON_ACCOUNT_UNAVAILABLE
        except TimeoutError:
            # HA-RohlikCZ adds the product first and refreshes the account after,
            # so a timeout usually means it is in the cart: don't call it a failure.
            _LOGGER.warning("Adding product %s timed out; it may have been added", product_id)
            return REASON_TIMEOUT
        except Exception as err:  # noqa: BLE001 - any failure, e.g. vol.Invalid on a schema change
            _LOGGER.warning("Adding product %s failed: %s", product_id, err)
            return REASON_ERROR

        # HA-RohlikCZ lists only the products whose request succeeded; a network
        # failure there also shows up here as "refused".
        added = (response or {}).get("added_products") or []
        if product_id not in {int(pid) for pid in added}:
            _LOGGER.warning("The shop did not add product %s", product_id)
            return REASON_REFUSED
        return None

    async def search(
        self, query: str, *, favourite: bool = False, limit: int = 3
    ) -> list[Candidate] | None:
        """Search the account's shop. Return [] if nothing matched, None on failure."""
        try:
            entry_id = self._resolve().entry_id
            async with asyncio.timeout(SEARCH_TIMEOUT):
                response = await self._hass.services.async_call(
                ROHLIK_DOMAIN,
                "search_product",
                    {
                        "config_entry_id": entry_id,
                        "product_name": query,
                        "limit": limit,
                        "favourite": favourite,
                    },
                    blocking=True,
                    return_response=True,
                )
        except Exception as err:  # noqa: BLE001 - any failure means "no answer"
            _LOGGER.warning("Searching for %r failed: %s", query, err or type(err).__name__)
            return None
        if not response or "search_results" not in response:
            # HA-RohlikCZ returns {} when the request failed.
            _LOGGER.warning("Searching for %r failed", query)
            return None
        return [
            Candidate(
                id=int(item["id"]),
                name=item.get("name") or "",
                amount=item.get("amount") or "",
                price=item.get("price") or "",
            )
            for item in response["search_results"]
            if item.get("id") is not None and item.get("name")
        ]
