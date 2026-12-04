# Rohlík Barcode: design

A Home Assistant integration that turns a barcode scan into an item in your Rohlík Group cart, with a built-in barcode database that grows as you scan new products.

Status: draft for review. Date: 2026-12-04.

## 1. Goals and non-goals

**Goals**

- Scan a product at home and have it added to the cart of the household's Rohlík Group account, with no hand-written automation.
- Ship a built-in database that maps barcodes to products, and let users teach it new products by scanning them.
- Support every shop that HA-RohlikCZ supports (Rohlík.cz, Knuspr.de, Gurkerl.at, Kifli.hu, Sezamo.ro) without ever confusing one shop's products with another's.
- Report each result (added, unknown, failed) so households can build their own feedback: spoken announcements, a scanner LED, phone notifications.

**Non-goals**

- Other retailers, or a home pantry inventory. The integration is Rohlík Group only.
- Talking to Rohlík directly. All shop access goes through HA-RohlikCZ (section 4.1).
- Reading the scanner hardware. Any scanner that fires a Home Assistant event, or any automation that calls the integration's action, is a source (section 6).

## 2. Verified facts the design rests on

These were checked against the live shops and the current code on 2026-12-04.

1. **Product IDs belong to one shop.** I looked up the 15 mapped Czech product IDs and 49 IDs from searches for international brands (Nutella, Pfanner, Coca-Cola Zero, Milka, Barilla) in all five shops. Every product has a different ID in each shop, for example Nutella is `1308779` (cz), `13534` (de), `9469` (at), `29773` (hu) and `7424` (ro). Worse, the same number is often a different product elsewhere: Knuspr.de's Nutella `13534` is a Messner Krainer product on Gurkerl.at and mustard on Kifli.hu. Czech IDs (about 700,000 to 1,480,000) did not exist in the other shops, but the other four all use IDs below about 110,000 and collide with each other.
2. **The EAN is the only identifier shared across shops**, but Rohlík cannot search by it. Searching an EAN returns no results, while searching the product's name finds it. The product detail endpoint (`/api/v1/products/{id}`) has no EAN field.
3. **Open Food Facts knows most products, but not their Rohlík IDs.** It returned a name for 11 of the 15 mapped EANs. Some names are in English ("Miil | Butter"), so a name from Open Food Facts can suggest a Rohlík product but is not reliable enough to add one unconfirmed.
4. **HA-RohlikCZ's actions return data.** `rohlikcz.add_to_cart`, `rohlikcz.search_product` and `rohlikcz.get_cart_content` support responses. Each takes a `config_entry_id` naming the Rohlík account.
5. **`rohlikcz.add_to_cart` does not fail when the shop refuses a product.** It returns `{"added_products": [<ids>]}` and logs a warning, so a refused product shows up only as a missing ID in that list.
6. **The account's shop is stored in its config entry** as `entry.data["site"]` (`cz`, `de`, `at`, `hu` or `ro`). Entries created before shop selection existed have no key and are Rohlík.cz.
7. **Search results do not say whether an item is in stock.** The raw search response has `inStock` and `unavailabilityReason`, but `ProductSearchResult` in `rohlik_api` drops them.

## 3. Architecture

```
scanner ──event──▶ Rohlík Barcode ──actions──▶ HA-RohlikCZ ──▶ shop
                    │   ▲
                    │   └── Open Food Facts (candidate names only)
                    ├── built-in database (read-only, ships with releases)
                    ├── household database (HA storage, writable)
                    └──▶ result event, sensors, notifications
```

- A separate custom integration in its own repository (HACS expects one integration per repository). Working names: domain `rohlik_barcode`, title "Rohlík Barcode".
- `manifest.json` lists `rohlikcz` under `dependencies`, so it loads after HA-RohlikCZ.
- It never imports HA-RohlikCZ's code or `rohlik_api`. It calls HA-RohlikCZ's actions with `hass.services.async_call(..., blocking=True, return_response=True)`. This keeps the two integrations on independent release cycles and avoids two integrations pinning different versions of `rohlik_api`, which Home Assistant cannot install side by side.
- The one exception is reading `entry.data["site"]` from the HA-RohlikCZ config entry to learn the shop (fact 6). If HA-RohlikCZ later exposes the shop another way, switch to that (section 10).

## 4. Data model

### 4.1 Keys

Every mapping is keyed by **(shop, EAN)**, never by EAN alone (fact 1). The shop always comes from the configured Rohlík account, never from the scan or from user input, so a mapping for one shop can never be applied to another.

### 4.2 Built-in database

A JSON file shipped inside the integration (`custom_components/rohlik_barcode/data/products.json`), replaced on every update and never written at runtime:

```json
{
  "version": 1,
  "products": [
    {
      "ean": "8595643813046",
      "shops": {
        "cz": {"id": 1462148, "name": "Miil Máslo 82%"}
      }
    }
  ]
}
```

One row per EAN, with one entry per shop that has been mapped. The 15 existing mappings in HA-RohlikCZ's `barcode_to_product_id.json` become the first `cz` entries. The other shops start empty.

The stored `name` is what the shop called the product when it was mapped. It is used for display and for the safety check in section 5.4.

### 4.3 Household database

Stored with Home Assistant's `Store` helper under `.storage/rohlik_barcode`, shared by all entries of the integration:

```json
{
  "version": 1,
  "mappings": {
    "cz": {
      "8595643813046": {
        "id": 1462148,
        "name": "Miil Máslo 82%",
        "source": "notification",
        "created": "2026-12-04T10:00:00+01:00",
        "last_used": "2026-12-05T08:12:00+01:00",
        "uses": 7
      }
    }
  },
  "blocked": {
    "cz": ["8594000000000"]
  }
}
```

- A household mapping takes priority over the built-in one for the same shop and EAN, so a household can correct a wrong built-in entry.
- `blocked` lists barcodes the household chose to ignore (for example the barcode on a bag of dog food that Rohlík doesn't sell). Scanning one produces the result `ignored` and no notification.
- `source` records how the mapping was made: `notification`, `dashboard`, `cart_watch` or `action`.

### 4.4 Normalising barcodes

The same product can be scanned in several formats, so every scan is normalised before lookup:

| Scanned | Stored as |
|---|---|
| EAN-13 / EAN-8 | as is, after checking the check digit |
| UPC-A (12 digits) | EAN-13 with a leading `0` |
| GTIN-14 with leading `0` | the EAN-13 it contains |
| GS1 DataMatrix / QR with AI `(01)` | the GTIN, converted as above |
| UPC-E | expanded to UPC-A, then as above |
| anything else | not a product barcode: checked for a control code (section 7), otherwise result `invalid` |

EANs starting with `20` to `29` are in-store codes, often with a price or weight embedded (for example meat and cheese packed by the shop). They are not unique products, so the first version treats them as `invalid` and logs them. See open question 1.

## 5. Processing a scan

### 5.1 Inputs

- **Events.** The config flow asks for the event type (default `esphome.barcode_scanned`, as fired by the ESPHome scanner) and, optionally, a value of the event's `device` field to accept, for households with several scanners. The barcode is read from the event's `barcode` field.
- **Action.** `rohlik_barcode.process_barcode` with `barcode` and optional `quantity`, so any other source (a phone app, a keyboard-wedge scanner via an automation, a test) can feed the integration.

Scans are processed one at a time per config entry (an `asyncio.Lock`), in arrival order. Repeated scans of the same product are intentional ("two packs of butter") and are not deduplicated; the ESPHome scanner already reports each physical scan once.

### 5.2 Steps

1. Normalise the barcode (section 4.4). Control codes go to section 7.
2. If the integration is paused (section 8), finish with result `paused`.
3. Look the EAN up: household mapping, then built-in, then `blocked`.
4. **Known product:** call `rohlikcz.add_to_cart` with the account, product ID and quantity. The product counts as added only if its ID is in the returned `added_products` (fact 5). Otherwise the result is `add_failed`.
5. **Unknown product:** result `unknown`, and start the teaching flow (section 6).
6. Update the household database (`last_used`, `uses`), the sensors, and fire the result event.

### 5.3 Result event

One event type, `rohlik_barcode_scan`, with:

| Field | Description |
|---|---|
| `result` | `added`, `add_failed`, `unknown`, `ignored`, `invalid`, `paused`, `control` |
| `barcode` | the barcode as scanned |
| `ean` | the normalised EAN, if any |
| `shop` | the account's shop code |
| `product_id`, `product_name` | when known |
| `quantity` | the quantity requested |
| `config_entry_id` | this integration's entry |

The integration plays no sounds and speaks nothing itself. The README will include ready-made automations for a spoken announcement and for the scanner's LED.

### 5.4 Safety check before adding (option, on by default)

Before adding a product from the **built-in** database, check that the ID still names the same product: fetch the product in the account's shop and compare its name with the stored name. If they don't match (a word-overlap score below a threshold), don't add it; finish with `add_failed`, reason `mismatch`, and treat the scan as unknown so the household can teach the right product.

This guards against stale built-in entries and against a mistake in the shared database. Household mappings skip the check, since the household confirmed them. It needs a product lookup action in HA-RohlikCZ (section 10), and the result can be cached for a day per product.

## 6. Teaching the integration a new product

When a scan is unknown, the integration records a **pending scan**: `{id, ean, shop, scanned_at, candidates}`. Pending scans expire after 24 hours. Several can be pending at once.

### 6.1 Finding candidates

1. **Open Food Facts** (option, on by default): fetch `https://world.openfoodfacts.org/api/v2/product/<ean>.json?fields=product_name,brands,quantity`, with a 5-second timeout and an identifying User-Agent as their API requires. The result is cached per EAN. Only the barcode is sent. Households that don't want to contact a third party can turn this off; they still get options 6.3 and 6.4.
2. **Rohlík search** with `rohlikcz.search_product` on the account, trying in turn: brand + product name, then product name, then brand. Results are combined without duplicates, up to 3 candidates.
3. If Open Food Facts doesn't know the EAN, there are no candidates. The household teaches the product with 6.3 or 6.4.

### 6.2 Phone notification (main path)

If a notification target is configured (one or more `notify.mobile_app_*` actions), send an actionable notification:

> **Unknown product** 8595643813046 (Open Food Facts: Miil Butter)
> [Miil Máslo 82%] [Milko Máslo] [Ignore]

- Each button's action ID encodes the pending scan and the choice, e.g. `ROHLIK_BARCODE_<pending id>_<product id>`. Android shows at most 3 buttons, so the notification offers the top two candidates and **Ignore**. The third candidate is on the dashboard (6.4).
- The integration listens for `mobile_app_notification_action`. Choosing a product saves the household mapping (`source: notification`), adds it to the cart with the original quantity, and fires a `rohlik_barcode_scan` event with result `added`. **Ignore** adds the EAN to `blocked`.
- With no candidates, the notification says so and points to options 6.3 and 6.4.

### 6.3 Cart watch (option)

For products that search can't find: after an unknown scan, the notification also says "or add it in the Rohlík app within 5 minutes". The integration takes a snapshot of the cart with `rohlikcz.get_cart_content`, then checks it every 20 seconds for 5 minutes.

- If exactly one new product appears, it sends a confirmation notification: "Link 8595643813046 to Miil Máslo 82%? [Yes] [No]". It never links without that confirmation, because the household may add something unrelated in the same window.
- If several new products appear, it lists up to 3 as choices.
- Quantity changes to products already in the cart are ignored.

Polling costs one request every 20 seconds only while a pending scan is being watched.

### 6.4 Dashboard and actions (always available)

- Sensor **Pending products** (section 8) lists pending scans and their candidates in its attributes.
- `rohlik_barcode.link` with `ean` and `product_id` (and optionally `add_to_cart`) saves a household mapping. With the product ID copied from the Rohlík website URL, this is the fallback that always works.
- `rohlik_barcode.unlink` removes a household mapping or unblocks an EAN.

## 7. Control barcodes

QR codes the household prints and keeps next to the scanner. The scanner reads them like any other code.

| Code | Effect |
|---|---|
| `RHB:QTY:<n>` | the next product scanned is added `n` times |
| `RHB:UNDO` | remove the last product this integration added, with the cart item ID from `get_cart_content` |
| `RHB:PAUSE` / `RHB:RESUME` | same as the switch in section 8 |

`RHB:UNDO` needs a "remove from cart" action in HA-RohlikCZ, which `rohlik_api` already supports (`cart.delete_item`). This table is a later milestone (section 12).

## 8. Entities

Per config entry, on one device "Rohlík Barcode (<account>)":

- **Last scan** sensor: state is the product name, or the barcode if unknown. Attributes: `result`, `ean`, `product_id`, `time`.
- **Pending products** sensor: state is the number of pending scans; attributes list them with candidates.
- **Adding to cart** switch: when off, scans are processed but nothing is added (result `paused`). Useful when scanning products to teach them without buying them.

## 9. Configuration

**Config flow**

1. Rohlík account: a selector over loaded `rohlikcz` config entries. The shop is read from it and shown, not asked.
2. Scan event type (default `esphome.barcode_scanned`) and optional device filter.
3. Notification targets for teaching (optional, multi-select of `notify` actions).

**Options flow**: Open Food Facts lookups (on), safety check (on), cart watch (off), default quantity (1).

More than one entry is allowed, for example two accounts in different shops with different scanners.

## 10. Changes needed in HA-RohlikCZ

| Change | Needed for | Required? |
|---|---|---|
| Action that returns one product's details in the account's shop: name, in stock, unavailability reason | Safety check (5.4), out-of-stock result | Recommended |
| `add_to_cart` reports refused products explicitly, with a reason, instead of only omitting them | Clear `add_failed` reasons | Recommended |
| Expose `inStock` in search results | Showing stock in teaching candidates | Nice to have |
| Action that removes a cart item | `RHB:UNDO` | Later |
| Action that returns products bought before, with counts | Ranking candidates by purchase history | Later |
| Expose the account's shop through a supported interface | Replacing the read of `entry.data["site"]` | Nice to have |

The integration's first version works without any of these. It reports `add_failed` without a reason and skips the safety check if the product action is missing.

## 11. Built-in database maintenance

- The file lives in the integration's repository at `custom_components/rohlik_barcode/data/products.json`.
- `rohlik_barcode.export_mappings` returns the household's mappings for one shop in the built-in file's format, so a household can submit them to the repository (an issue form or a pull request). Exporting is a deliberate action; nothing is sent automatically, because a household's mappings show what it buys.
- A CI check validates the file: check digits, integer IDs, known shop codes, no duplicate EANs, sorted order.
- A scheduled CI job (optional) re-checks every built-in entry against the shop's product endpoint and opens an issue for IDs that now return 404 or a different name.

## 12. Milestones

1. **v0.1**: config flow, event and action input, barcode normalisation, built-in and household databases, adding to cart with the `added_products` check, result event, sensors, switch, `link` / `unlink` / `export_mappings`, built-in database seeded with the 15 `cz` products.
2. **v0.2**: teaching by phone notification with Open Food Facts and Rohlík search; Pending products sensor.
3. **v0.3**: safety check and out-of-stock reporting (with the HA-RohlikCZ product action).
4. **v0.4**: cart watch, control barcodes (with the HA-RohlikCZ remove action).

## 13. Testing

- Unit tests for barcode normalisation, lookup priority, control codes and the cart diff, with no Home Assistant.
- Integration tests with `pytest-homeassistant-custom-component`, with HA-RohlikCZ's actions replaced by mocks: added, refused, unknown, teaching by notification, expiry of pending scans, two entries in different shops.
- The CI check of the built-in database (section 11).

## 14. Open questions

1. **In-store barcodes (prefix 20–29).** Rohlík's own fresh products may carry these, with the price or weight embedded. Mapping the product part of the code (without price and check digit) would work if Rohlík's codes follow the usual layout. This needs real labels to check.
2. **Cart watch confirmation.** Always ask before linking (as designed), or link automatically when exactly one product was added in the window?
3. **Quantity for weighed products.** Rohlík sells some products by weight; what quantity does one scan add?
4. **Naming.** `rohlik_barcode` / "Rohlík Barcode", or something shorter?
5. **Sharing the built-in database across shops.** Should a household mapping in `de` prompt the user to export it, or should exporting stay entirely manual?
