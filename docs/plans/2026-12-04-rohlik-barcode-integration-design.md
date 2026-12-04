# Rohlík Barcode: design

A Home Assistant integration that turns a barcode scan into an item in your Rohlík Group cart, with a built-in barcode database that grows as you scan new products.

Status: revised after review, being built as v0.1. Date: 2026-12-04.

## 1. Goals and non-goals

**Goals**

- Scan a product at home and have it added to the cart of the household's Rohlík Group account, with no hand-written automation.
- Ship a built-in database that maps barcodes to products, and let the household teach it new products from a phone notification.
- Support every shop HA-RohlikCZ supports (Rohlík.cz, Knuspr.de, Gurkerl.at, Kifli.hu, Sezamo.ro) without ever confusing one shop's products with another's.
- Report every result (added, unknown, failed, …) so households can build their own feedback: spoken announcements, a scanner LED.

**Non-goals**

- Other retailers, or a home pantry inventory.
- Talking to Rohlík directly. All shop access goes through HA-RohlikCZ.
- Reading scanner hardware. The ESPHome scanner's event and the `process_barcode` action are the inputs.

## 2. Verified facts

Checked against the live shops and the code on 2026-12-04.

1. **Product IDs belong to one shop.** The 15 mapped Czech IDs and 49 IDs found by searching all five shops for international brands each exist in one shop only. Nutella is `1308779` (cz), `13534` (de), `9469` (at), `29773` (hu), `7424` (ro). The same number is often a different product elsewhere: Knuspr.de's Nutella `13534` is a Messner Krainer product on Gurkerl.at and mustard on Kifli.hu.
2. **The EAN is the only identifier shared across shops, but Rohlík cannot search by it.** Searching an EAN finds nothing; the product detail endpoint has no EAN.
3. **Open Food Facts knows most products, not their Rohlík IDs.** It named 11 of the 15 mapped EANs, some only in English ("Miil | Butter").
4. **HA-RohlikCZ's actions return data.** `rohlikcz.add_to_cart` and `rohlikcz.search_product` support responses and take `config_entry_id` (`custom_components/rohlikcz/services.py:175-232`).
5. **`rohlikcz.add_to_cart` doesn't fail when the shop refuses a product.** It returns `{"added_products": [<ids>]}` with only the IDs whose request succeeded (`rohlik_api/services/cart.py:62-69`). A failed request to the shop (network error, HTTP error) is swallowed the same way, so it too looks like a refusal. It raises only when the account is not loaded (`ServiceValidationError`) or on an unexpected error (`HomeAssistantError`).
6. **The account's shop is `entry.data["site"]`**, missing meaning `cz` (`const.py:19-28`). The reconfigure flow can change it (`config_flow.py:181-217`), so it must be read on every scan.
7. **HA-RohlikCZ's actions exist only after its first successful refresh** (`__init__.py:79-85`), and an account reloads whenever its options change (`__init__.py:118-125`).
8. **`rohlikcz.add_to_cart` refreshes the whole account (11 requests) before it returns** (`hub.py:1283`, `rohlik_api/client.py:234-247`).
9. **ESPHome adds `device_id` to every `esphome.*` event** (Home Assistant `components/esphome/manager.py`), so scans can be filtered by scanner device.

## 3. Why a separate integration

Few HA-RohlikCZ users will own a scanner, and the barcode database, teaching flow and their settings would be a large part of HA-RohlikCZ for everyone else. A separate integration also releases database updates on its own schedule. The cost is that it reaches HA-RohlikCZ only through its actions, which section 5.3 handles.

- Lives in `custom_components/rohlik_barcode/` of the ha-barcode-scanner repository, installable from the Home Assistant Marketplace (formerly HACS). The Marketplace allows one integration per repository, which this is; the ESPHome firmware next to it is not installed by it.
- `manifest.json` lists `rohlikcz` in `after_dependencies`, not `dependencies`: the integration must load even when the account is not, and report that itself. The README says HA-RohlikCZ must be installed first.
- It never imports HA-RohlikCZ or `rohlik_api`. It reads only the `site` key of the linked HA-RohlikCZ entry, never the rest (which holds the credentials).

## 4. Data

### 4.1 Keys

Every mapping is keyed by **(shop, EAN)**. The shop always comes from the linked account at the moment of use, never from the scan or from user input.

### 4.2 Built-in database

`custom_components/rohlik_barcode/data/products.json`, shipped with each release and never written at runtime:

```json
{
  "version": 1,
  "products": [
    {"ean": "8595643813046", "shops": {"cz": {"id": 1462148, "name": "Miil Máslo 82%"}}}
  ]
}
```

Seeded with the 15 `cz` mappings from HA-RohlikCZ's `barcode_to_product_id.json`. Contributions are checked when they're submitted (section 9), not at scan time.

### 4.3 Household database

`Store` under `.storage/rohlik_barcode`, saved with a short delay:

```json
{
  "mappings": {"cz": {"8595643813046": {"id": 1462148, "name": "Miil Máslo 82%", "source": "teaching", "created": "…"}}},
  "blocked": {"cz": ["8594000000000"]},
  "pending": {"a1b2c3d4e5f60718": {"shop": "cz", "ean": "…", "quantity": 1, "scanned_at": "…", "adding": true, "searched": true, "hint": "…", "candidates": […]}},
  "adding_enabled": true
}
```

- Lookup order: household mapping → household block → built-in. A household can override or block a built-in mapping.
- No usage counters: they would record purchase habits for no feature.
- Pending scans are stored, so a restart doesn't orphan notifications already on phones. A pending scan whose first search hadn't finished is searched again on start.
- The database belongs to the domain, not the config entry: it is loaded once and survives reloads, so a reload in the middle of a tap can't lose a mapping.

### 4.4 Barcodes

The scanner sends plain text with no symbology information, so v0.1 accepts only what it can tell apart:

| Scanned (after removing whitespace and control characters) | Result |
|---|---|
| 13 digits, valid check digit | EAN-13 |
| 12 digits, valid check digit | UPC-A → EAN-13 with a leading `0` |
| 14 digits starting `0`, valid check digit | GTIN-14 → the EAN-13 it contains |
| 8 digits, valid check digit | EAN-8 (never UPC-E) |
| EAN-13 starting `2`, `02`, `04`, `05`, `98`, `99`; EAN-8 starting `0` or `2` | `unsupported` (in-store, coupon or restricted codes) |
| anything else | `invalid` |

GS1 element strings, GS1 Digital Link QR codes and UPC-E are left for later.

## 5. Processing a scan

### 5.1 Inputs

- The `esphome.barcode_scanned` event, optionally only from chosen scanner devices (by `device_id`).
- `rohlik_barcode.process_barcode` with `barcode` and `quantity`, for any other source.

Scans go into a queue handled by one worker, in order. Repeated scans of the same product are intentional and not deduplicated. Teaching lookups (section 6) run outside the worker so they don't hold up the next scan.

### 5.2 Steps

1. Normalise (4.4). `invalid` and `unsupported` finish here.
2. Read the shop from the linked account (4.1).
3. Look up (4.3 order). Blocked → `ignored`.
4. **Known product:** if **Add to cart** was off when the scan arrived → `paused` (judged on arrival, not when a queued scan's turn comes). Otherwise call `rohlikcz.add_to_cart`. Added only if the ID is in `added_products`; otherwise `add_failed` with reason `refused`.
5. **Unknown product:** `unknown`, and start teaching (section 6), also when paused.
6. Fire the result.

### 5.3 When HA-RohlikCZ is unavailable

| Situation | Result |
|---|---|
| Linked account removed | `add_failed`, reason `account_unavailable`; a Repairs issue points to the Reconfigure step, which links another account. If an HA-RohlikCZ entry with the same unique ID appears (removed and re-added), the integration re-links to it and clears the issue. |
| Account not loaded (starting, reloading, offline at start) or its actions missing | `add_failed`, reason `account_unavailable` |
| The action raises any other error | `add_failed`, reason `error` |

Nothing is raised out of the event listener, and the integration's own setup never waits for the account.

### 5.4 Results

Bus event `rohlik_barcode_scan` and an event entity **Scan** with the same data:

| Field | Description |
|---|---|
| `result` | `added`, `add_failed`, `unknown`, `linked`, `ignored`, `paused`, `invalid`, `unsupported` |
| `reason` | for `add_failed`: `refused` (includes a failed request, fact 5), `account_unavailable`, `timeout` (no answer within 60 s; HA-RohlikCZ adds before it refreshes, so the product may well be in the cart), `error` |
| `barcode`, `ean`, `shop` | the scan; `None` for `invalid`, so private QR content (Wi-Fi passwords) isn't recorded |
| `product_id`, `product_name`, `quantity` | when known |
| `source` | `scan`, `action`, `teaching` |

`linked` means a product was taught without being added (paused, or answered too late, see 6.3).

## 6. Teaching a new product

### 6.1 Pending scans

An unknown scan creates a pending scan keyed by (shop, EAN), with a random ID. Scanning the same unknown product again within 15 minutes adds to its quantity (capped at 99) instead of creating another; a later scan restarts the quantity, because the earlier one may already be in an ordered cart. Pending scans expire after 24 hours. Scans are processed one at a time, in order. If the account moves to another shop, a pending scan is dropped (and its notification cleared) the next time it would be searched: its candidates and any new search would be for the other shop.

### 6.2 Candidates

1. **Open Food Facts** (asked in the config flow, on by default): the product's name in the shop's language (`product_name_cs`, `_de`, `_hu`, `_ro`), falling back to `product_name`, plus brand. Only the EAN is sent, with a User-Agent naming the project. Results are cached in memory (hits for a week, misses for an hour).
2. **Rohlík search** with `rohlikcz.search_product`: brand + name, then name, then brand. The first query also searches the account's favourites, which rank first. Up to 2 candidates are kept. A search response of `{}` is a failure, `{"search_results": []}` a genuine miss.
3. The household's own search text (6.3) replaces both.

### 6.3 Phone notification

Sent to the notify actions chosen in the options (any `notify.*` action, including groups), with tag `rohlik_barcode_<id>` so a later update replaces it:

> **Unknown product (×2)**
> 8595643813046 · Miil Butter
> 1. Miil Máslo 82% · 250 g · 54,90 Kč
> 2. Milko Máslo · 250 g · 49,90 Kč
>
> [1] [2] [Search]

- Buttons are short (`1`, `2`) because long product names are cut off; the details are in the text.
- **Search** is a text-reply action: the household types a name, the integration searches it and updates the same notification with new candidates. This covers products Open Food Facts doesn't know.
- Action IDs are `RHB_<pending id>_<choice>`. The choice is the candidate's product ID, accepted only if it is one of the stored candidates. Not an index: a phone may still show an older list after a new Search, and an index would then pick a different product. A tap on a product no longer offered does nothing.
- Choosing a candidate saves the household mapping and, if **Add to cart** is on and the last scan of it was less than 15 minutes ago, adds the pending quantity to the cart (`added`). Otherwise it links only (`linked`), so a tap hours later doesn't add to a cart that may already be ordered. **Add to cart** is judged twice: it must have been on when the product was scanned and still be on at the tap. The mapping is saved before anything is awaited, so a scan arriving meanwhile already finds it.
- After a tap or the `link` action, the notification is replaced (same tag) by the outcome: "Added to the cart", "Remembered, not added to the cart", "Remembered, but it could not be added" or, after a timeout, "check the cart". Block and expiry clear it with `clear_notification`. Both go only to `mobile_app_*` targets: other notify services can't replace a message, and would deliver `clear_notification` as text. They get the question only.
- Notifications are sent one at a time, and a question is not sent once its scan is resolved, so a slow question can't land after its outcome.
- A failed Search keeps the earlier candidates and says the search failed. If every search of the first, automatic round failed (account not loaded, say), the notification says so and the scan stays unsearched: the next scan of it, or the next start, searches again. An older search finishing after a newer one is discarded.
- A Search reply is cut to 100 characters. A tap on a resolved or expired scan does nothing.
- Notification text is English or Czech, following Home Assistant's language.

### 6.4 Without a phone

- **Pending products** sensor: state is the number of pending scans; attributes list them with candidates (excluded from the recorder).
- `rohlik_barcode.link` (`barcode`, `product_id`, `add_to_cart`): saves a household mapping, e.g. with the product ID from the Rohlík website URL. Resolves a matching pending scan.
- `rohlik_barcode.block` and `rohlik_barcode.unlink` (`barcode`): block a barcode, or remove a household mapping or block.

## 7. Entities

One device, "Rohlík Barcode":

- **Scan** event entity, event types as in 5.4.
- **Pending products** sensor.
- **Add to cart** switch, its state kept in the Store. When off, known products are not added (`paused`); teaching still works and links without adding.

## 8. Configuration

One config entry (`single_config_entry`).

- **Config flow:** HA-RohlikCZ account (aborts if none exists), Open Food Facts lookups, scanner devices (optional, ESPHome devices), notify actions (optional).
- **Options flow:** scanner devices, notify actions, Open Food Facts lookups.
- **Reconfigure:** links another HA-RohlikCZ account.
- **Removing** the integration drops pending scans but keeps the household's mappings and blocks in `.storage/rohlik_barcode`, so removing and re-adding loses nothing. Delete that file to forget them.

## 9. Built-in database maintenance

> Superseded by `2026-12-04-rohlik-barcode-contributions-design.md`: names are no longer stored, and contributions come in through a pre-filled issue, a check workflow and a maintainer's label.

- Contributions arrive as pull requests to `data/products.json`. Exporting a household's mappings is manual: copy them from `.storage/rohlik_barcode` (the Pending sensor's attributes are not recorded, so its history has nothing to copy). A public pull request reveals what a household buys, which the README says.
- A test validates the file: check digits, integer IDs, known shop codes, no duplicate EANs.
- Later: CI checks each contributed (shop, ID) against the shop's product cards and its name against the EAN's Open Food Facts name.

## 10. Changes wanted in HA-RohlikCZ

| Change | Why | Priority |
|---|---|---|
| `add_to_cart` returns right after adding and refreshes in the background (debounced), not with 11 requests first | Every scan waits for the full refresh (fact 8); a burst of scans risks rate limits | Required for good behaviour, not for correctness |
| `add_to_cart` reports refused products with a reason | Clearer `add_failed` | Later |
| Product cards action (name, in stock) built on `products.get_cards` | Stock in candidates, out-of-stock result | Later |
| Cart quantity update | Undo one scan | Later |
| Products bought before | Better candidate ranking than favourites | Later |

## 11. Milestones

1. **v0.1 (this build):** sections 4–8.
2. **Later:** HA-RohlikCZ changes above, GS1 and Digital Link barcodes, control barcodes (quantity, undo with a quantity update), CI checks of contributions, more notification languages.

Dropped after review: a safety check at scan time (it compared a stored name with itself; integrity belongs at contribution time), cart watch (replaced by the Search reply), multiple entries, usage counters, the export action.

## 12. Testing

- Unit tests for barcode normalisation and the built-in file.
- Integration tests with `pytest-homeassistant-custom-component`, with HA-RohlikCZ's actions mocked: added, refused, account unavailable, paused, blocked, unknown → notification → choice → added / linked, Search reply, quantity merge, expiry, restart with pending scans, config and options flow.
