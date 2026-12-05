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
CONF_UPDATE_LIST: Final = "update_list"
CONF_GITHUB_TOKEN: Final = "github_token"
CONF_SHARE_AUTOMATICALLY: Final = "share_automatically"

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
REPOSITORY: Final = "dvejsada/ha-barcode-scanner"
REPOSITORY_URL: Final = f"https://github.com/{REPOSITORY}"
USER_AGENT: Final = f"HomeAssistant-RohlikBarcode/0.3 (+{REPOSITORY_URL})"
OFF_USER_AGENT: Final = USER_AGENT
OFF_TIMEOUT: Final = 5
OFF_CACHE_HIT: Final = timedelta(days=7)
OFF_CACHE_MISS: Final = timedelta(hours=1)

STORAGE_KEY: Final = DOMAIN
STORAGE_VERSION: Final = 2
STORAGE_SAVE_DELAY: Final = 5

ISSUE_ACCOUNT_MISSING: Final = "account_missing"

# Product names, for display only: read from the shop's public product page.
SHOP_DOMAINS: Final = {
    "cz": "www.rohlik.cz",
    "de": "www.knuspr.de",
    "at": "www.gurkerl.at",
    "hu": "www.kifli.hu",
    "ro": "www.sezamo.ro",
}
NAME_URL: Final = "https://{domain}/api/v1/products/{product_id}"
NAME_TIMEOUT: Final = 3
# After the add returns, a scan waits at most this long for a name not cached yet.
NAME_WAIT: Final = 1
NAME_MAX_AGE: Final = timedelta(days=30)
NAME_BACKOFF: Final = timedelta(minutes=10)
NAME_BREAKER_FAILURES: Final = 5
NAME_BREAKER_PAUSE: Final = timedelta(hours=1)

# Sharing taught products (a pre-filled GitHub issue).
SHARE_ISSUE_URL: Final = f"{REPOSITORY_URL}/issues/new"
SHARE_TEMPLATE: Final = "add-products.yml"
SHARE_FIELD: Final = "products"
SHARE_MAX_LINES: Final = 100
SHARE_AGAIN_AFTER: Final = timedelta(days=60)
SHARE_NOTIFICATION_ID: Final = f"{DOMAIN}_share"
# Sharing with a GitHub token: the integration creates the issue itself.
GITHUB_API_URL: Final = f"https://api.github.com/repos/{REPOSITORY}"
GITHUB_TIMEOUT: Final = 30
SHARE_LABEL: Final = "products"
# After a product is taught, wait this long so products taught together share one issue.
SHARE_DELAY: Final = timedelta(minutes=10)
# Batches sent in one automatic share at most (100 products each).
SHARE_MAX_BATCHES: Final = 5
SHARE_CONFIRMATIONS: Final = (
    "Each barcode is exactly this product (same size and variant), not a substitute.",
    "I understand this issue is public.",
)

# The built-in list, kept current from the repository's main branch.
BUILTIN_URL: Final = (
    f"https://raw.githubusercontent.com/{REPOSITORY}/main/"
    "custom_components/rohlik_barcode/data/products.json"
)
BUILTIN_STORAGE_KEY: Final = f"{DOMAIN}.builtin"
BUILTIN_STORAGE_VERSION: Final = 1
BUILTIN_UPDATE_INTERVAL: Final = timedelta(hours=24)
BUILTIN_TIMEOUT: Final = 30
BUILTIN_MAX_BYTES: Final = 5_000_000

# Dispatcher signal: entities refresh when the state of the manager changes.
SIGNAL_UPDATE: Final = f"{DOMAIN}_update"
