# Rohlík Barcode

Scan a product at home and it lands in your Rohlík cart. Products the integration doesn't know yet are taught from a phone notification, once, and remembered.

Works with every shop of the [Rohlík.cz integration](https://github.com/dvejsada/HA-RohlikCZ): Rohlík.cz, Knuspr.de, Gurkerl.at, Kifli.hu and Sezamo.ro.

## Requirements

- Home Assistant 2025.3 or newer.
- The [Rohlík.cz integration](https://github.com/dvejsada/HA-RohlikCZ) 1.3.0 or newer, installed and set up first.
- A scanner: the [ESPHome barcode scanner](../README.md) in this repository, or anything that calls the `rohlik_barcode.process_barcode` action.
- Optional: the Home Assistant Companion app on your phone, to teach unknown products.

## Installation

Copy `custom_components/rohlik_barcode` into the `custom_components` folder of your Home Assistant configuration and restart. Then add **Rohlík Barcode** under **Settings → Devices & services**, and choose:

- **Rohlík account**: products go to this account's cart, in its shop.
- **Look up unknown barcodes on Open Food Facts**: sends only the barcode of an unknown product to [Open Food Facts](https://world.openfoodfacts.org), to suggest matching products. Turn it off to never contact it.
- **Scanners**: the ESPHome scanners to accept scans from; empty accepts all.
- **Ask about unknown products via**: notify actions such as `mobile_app_your_phone`. Other notify actions (a group, Telegram…) get the question too, but nothing after it: only Companion app phones have the buttons, and only there is the question replaced by the outcome once it's answered.

## How it works

Each scan is looked up by barcode **in your account's shop**: Rohlík product numbers differ between shops, and the same number is often a different product in another shop, so a mapping only ever applies to the shop it was made for.

- **Known product**: added to the cart.
- **Unknown product**: your phone gets a notification with up to two matching products, found by the product's name on Open Food Facts (your favourites first). Tap **1** or **2** to remember it and add it to the cart, or tap **Search** and type a name to look again. The notification then says what happened ("Added to the cart", or "Remembered, not added to the cart"). Scanning it again within 15 minutes, before you answer, raises the quantity.

A notification answered more than 15 minutes after the scan remembers the product without adding it, so a late answer never changes a cart you may already have ordered. The same goes for a product scanned while **Add to cart** was off: what counts is the switch at the time of the scan. Unanswered scans expire after 24 hours.

The integration starts with a small built-in list of products (Rohlík.cz only, for now). What your household teaches it is stored in Home Assistant and takes priority over the built-in list. It is kept when you remove the integration; to use another Rohlík account, choose **Reconfigure** on the integration instead. Products taught for one shop don't carry over to another.

### Entities

| Entity | |
|---|---|
| **Scan** (event) | Fires for every scan; the event type is the result (below). |
| **Pending products** (sensor) | Unknown products waiting to be taught, with the suggested products in the `pending` attribute. |
| **Add to cart** (switch) | Turn off to stop adding to the cart. Unknown products are still taught, and only remembered. |

### Results

Each scan fires the event `rohlik_barcode_scan` (and the **Scan** entity) with:

| Field | |
|---|---|
| `result` | `added`, `add_failed`, `unknown`, `linked` (taught without adding), `ignored`, `paused`, `invalid` (not a product barcode), `unsupported` (in-store or coupon code) |
| `reason` | for `add_failed`: `refused` (the shop didn't add it: out of stock, not sold, or the request to the shop failed), `account_unavailable` (the Rohlík account is not loaded), `timeout` (no answer within a minute: it may well be in the cart, check before scanning again), `error` |
| `barcode`, `ean`, `shop` | the scan |
| `product_id`, `product_name`, `quantity` | when known |
| `source` | `scan`, `action` or `teaching` |

The **Scan** entity's history is recorded like any other entity's, so it is a log of what your household scanned. Exclude `event.rohlik_barcode_scan` from the [recorder](https://www.home-assistant.io/integrations/recorder/) if you don't want that. Codes that aren't product barcodes (a Wi-Fi QR code, say) are reported without their content.

### Actions

| Action | |
|---|---|
| `rohlik_barcode.process_barcode` | Handle a barcode as if it was scanned, with a `quantity`. |
| `rohlik_barcode.link` | Remember a barcode as a product ID: the number in the product's address on the shop's website (`…/1462148-miil-maslo-82`). Set `add_to_cart` to also add it. |
| `rohlik_barcode.block` | Ignore a barcode from now on, e.g. a product the shop doesn't sell. |
| `rohlik_barcode.unlink` | Forget the household's link or block for a barcode. |

## Feedback examples

Announce each scan on a speaker:

```yaml
automation:
  - alias: "Rohlík: announce scans"
    triggers:
      - trigger: event
        event_type: rohlik_barcode_scan
    conditions:
      - condition: template
        value_template: "{{ trigger.event.data.result in ['added', 'add_failed', 'unknown'] }}"
    actions:
      - action: tts.speak
        target:
          entity_id: tts.google_translate_cs_cz
        data:
          media_player_entity_id: media_player.kitchen
          message: >-
            {% set d = trigger.event.data %}
            {% if d.result == 'added' %}Přidáno: {{ d.product_name }}.
            {% elif d.result == 'unknown' %}Tento výrobek neznám, poslala jsem dotaz do telefonu.
            {% else %}{{ d.product_name or 'Výrobek' }} se nepodařilo přidat.{% endif %}
```

Flash the scanner's LED when a product could not be added:

```yaml
automation:
  - alias: "Rohlík: scanner LED on failure"
    triggers:
      - trigger: event
        event_type: rohlik_barcode_scan
        event_data:
          result: add_failed
    actions:
      - repeat:
          count: 3
          sequence:
            - action: light.turn_on
              target:
                entity_id: light.atom_qrcode_scanner_scanner_led
            - delay: 0.2
            - action: light.turn_off
              target:
                entity_id: light.atom_qrcode_scanner_scanner_led
            - delay: 0.2
```

## Contributing products

The built-in list is `custom_components/rohlik_barcode/data/products.json`. One row per barcode, with the product number and name for each shop:

```json
{"ean": "8595643813046", "shops": {"cz": {"id": 1462148, "name": "Miil Máslo 82%"}}}
```

Pull requests adding products are welcome; keep the list sorted by barcode. Your household's own mappings are in `.storage/rohlik_barcode` of your configuration. Note that a public pull request shows what your household buys.

## Development

```sh
pip install -r requirements_test.txt
pytest
```
