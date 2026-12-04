"""Constants for Rohlík Barcode."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "rohlik_barcode"
ROHLIK_DOMAIN: Final = "rohlikcz"

# Config entry data
CONF_ROHLIK_ENTRY_ID: Final = "rohlik_entry_id"
CONF_ROHLIK_UNIQUE_ID: Final = "rohlik_unique_id"

# Config entry options
CONF_DEVICES: Final = "devices"
CONF_NOTIFY: Final = "notify"
CONF_OPEN_FOOD_FACTS: Final = "open_food_facts"

# HA-RohlikCZ: the config entry key holding the shop; missing means Rohlík.cz.
ROHLIK_CONF_SITE: Final = "site"
DEFAULT_SHOP: Final = "cz"

# Input event fired by the ESPHome scanner.
SCANNER_EVENT: Final = "esphome.barcode_scanned"

# Result event fired by this integration.
RESULT_EVENT: Final = f"{DOMAIN}_scan"

MOBILE_APP_ACTION_EVENT: Final = "mobile_app_notification_action"
ACTION_PREFIX: Final = "RHB"

RESULT_ADDED: Final = "added"
RESULT_ADD_FAILED: Final = "add_failed"
RESULT_UNKNOWN: Final = "unknown"
RESULT_LINKED: Final = "linked"
RESULT_IGNORED: Final = "ignored"
RESULT_PAUSED: Final = "paused"
RESULT_INVALID: Final = "invalid"
RESULT_UNSUPPORTED: Final = "unsupported"
RESULTS: Final = [
    RESULT_ADDED,
    RESULT_ADD_FAILED,
    RESULT_UNKNOWN,
    RESULT_LINKED,
    RESULT_IGNORED,
    RESULT_PAUSED,
    RESULT_INVALID,
    RESULT_UNSUPPORTED,
]

REASON_REFUSED: Final = "refused"
REASON_ACCOUNT_UNAVAILABLE: Final = "account_unavailable"
REASON_ERROR: Final = "error"
# No answer in time: HA-RohlikCZ adds first and refreshes after, so it may be in the cart.
REASON_TIMEOUT: Final = "timeout"

SOURCE_SCAN: Final = "scan"
SOURCE_ACTION: Final = "action"
SOURCE_TEACHING: Final = "teaching"

# Teaching
PENDING_EXPIRY: Final = timedelta(hours=24)
# A notification answered later than this links the product without adding it.
ADD_WINDOW: Final = timedelta(minutes=15)
MAX_CANDIDATES: Final = 2
MAX_QUANTITY: Final = 99
MAX_REPLY_LENGTH: Final = 100

# Open Food Facts: product name language for each shop.
SHOP_LANGUAGE: Final = {"cz": "cs", "de": "de", "at": "de", "hu": "hu", "ro": "ro"}
OFF_URL: Final = "https://world.openfoodfacts.org/api/v2/product/{ean}.json"
OFF_USER_AGENT: Final = (
    "HomeAssistant-RohlikBarcode/0.1 (https://github.com/dvejsada/ha-barcode-scanner)"
)
OFF_TIMEOUT: Final = 5
OFF_CACHE_HIT: Final = timedelta(days=7)
OFF_CACHE_MISS: Final = timedelta(hours=1)

STORAGE_KEY: Final = DOMAIN
STORAGE_VERSION: Final = 1
STORAGE_SAVE_DELAY: Final = 5

ISSUE_ACCOUNT_MISSING: Final = "account_missing"

# Dispatcher signal: entities refresh when the state of the manager changes.
SIGNAL_UPDATE: Final = f"{DOMAIN}_update"
