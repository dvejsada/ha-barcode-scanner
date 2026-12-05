# Home Assistant Barcode Scanner

A barcode scanner for Home Assistant, and an integration that turns scans into a Rohlík shopping cart. This repository has two parts:

- **[The scanner](#the-scanner)**: ESPHome firmware for an M5Stack barcode scanner. Each scan fires an event in Home Assistant, for any automation to use.
- **[Rohlík Barcode](#rohlík-barcode-integration)**: a Home Assistant integration that adds each scanned product to your Rohlík.cz, Knuspr.de, Gurkerl.at, Kifli.hu or Sezamo.ro cart, and asks on your phone about products it doesn't know yet. Install it from the Marketplace:

  [![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=dvejsada&repository=ha-barcode-scanner&category=integration)

## The scanner

No soldering or 3D printing required! Just put the two [components](#components) together and adopt the device in the ESPHome Device Builder using the provided `esphome_barcode_scanner.yaml` file.

### Installation

1. Plug the Atom Lite into the Atomic QRCode2 Base.
2. In the ESPHome Device Builder, create a device and replace its configuration with [`esphome_barcode_scanner.yaml`](esphome_barcode_scanner.yaml). Keep the `api` encryption key and `ota` password the builder generated for you.
3. Make sure `wifi_ssid` and `wifi_password` exist in your ESPHome secrets.
4. Install. The `uart_readline` component is downloaded from this repository automatically. If you prefer a local copy, copy `esphome/custom_components` into the `esphome` folder of your Home Assistant `config/` folder and switch `external_components` to the commented-out `local` source.

### Usage

Press the button on the Atom (or the **Test Manual Scan** button in Home Assistant). The scanner reads for up to 3 seconds (`scan_timeout` in `substitutions`) and stops as soon as a code is read.

Each scan:

- sets the **Barcode Scanner** text sensor to the code, and
- fires the Home Assistant event `esphome.barcode_scanned` with `barcode` and `device` in its data.

Use the event in automations: it fires for every scan, also when the same code is scanned twice in a row, which does not change the sensor state. It also carries the full code, while the sensor state is cut to 255 characters, the Home Assistant limit.

```yaml
automation:
  - alias: "Barcode scanned"
    triggers:
      - trigger: event
        event_type: esphome.barcode_scanned
    actions:
      - action: persistent_notification.create
        data:
          message: "Scanned {{ trigger.event.data.barcode }}"
```

#### `uart_readline` options

| Option         | Default | Description |
| -------------- | ------- | ----------- |
| `idle_timeout` | `50ms`  | A message is complete when the scanner has sent nothing for this long. |
| `max_length`   | `1024`  | Longer messages are dropped with a warning in the log rather than split. Keep it at or below the UART `rx_buffer_size`. |

Replies the scanner sends to configuration commands are not published; they are logged as `Scanner reply ...: OK` or `Scanner rejected command ...`.

By default the scanner sends each code with no suffix. If you configure one, use CR and/or LF (for example `[0x21, 0x51, 0xC2, 0x00, 0x02, 0x0D, 0x0A]`); a NUL suffix is not supported, as it cannot be told apart from the scanner's command replies.

Run the parser tests on any machine with a C++17 compiler:

```sh
g++ -std=c++17 -Wall -Wextra -I esphome/custom_components/uart_readline tests/test_frame_parser.cpp -o test_frame_parser && ./test_frame_parser
```

### Components

#### Atom Lite

| Image       | Description |
| ----------- | ----------- |
| ![Atom Lite](https://shop.m5stack.com/cdn/shop/products/1_2_c215b5d9-d41a-4ab8-ad54-b2531930f075_1200x1200.jpg?v=1655692122)     | Atom-Lite is a very compact development board in the M5Stack development kit series, with a size of only 24.0 x 24.0 mm, providing more GPIO for user customization, making it very suitable for embedded smart hardware development. The main controller uses the ESP32-PICO-D4 solution, integrates a Wi-Fi module, has a built-in 3D antenna, and features 4 MB of SPI flash, providing Infra-Red, RGB Led, button, and GROVE/HY2.0 interfaces. The onboard USB Type-C interface allows for quick program upload and download, and there is an M2 screw hole on the back for fixing.     |

[Atom Lite](https://docs.m5stack.com/en/core/ATOM%20Lite)

#### Atomic QRCode2 Base

| Image       | Description |
| ----------- | ----------- |
| ![Atomic QRCode2 Base](https://shop.m5stack.com/cdn/shop/files/1_931d997c-42e2-4f0c-bd14-bfc723c97898_1200x1200.webp?v=1718936666)      | Atomic QRCode2 Base is a 1D/2D code scanning base designed specifically for the ATOM series hosts. It supports three types of 2D codes and eight types of 1D codes that are mainstream in the market. The base is equipped with a buzzer and a fill light LED, providing sound prompts in different states and assisting with focus and aiming through a red LED. The module uses TTL for communication, allowing easy data transmission via a serial port. You can use the ESP32 built into the M5Atom host to transmit scanned data to the receiving end for processing, either wired or wirelessly. The back of the base is equipped with magnets, M3 screw holes, and LEGO-compatible holes, offering multiple installation options. It is suitable for logistics, retail, manufacturing, and other fields.   |


[Atomic QRCode2 Base](https://docs.m5stack.com/en/atom/Atomic%20QRCode2%20Base)

The scanner command reference is in the [Atomic QRCode2 Base protocol manual](https://m5stack-doc.oss-cn-shenzhen.aliyuncs.com/536/Atomic-QRCode2-Base-Protocol-EN.pdf).

### Troubleshooting

#### The scanner beeps, but no code reaches Home Assistant

The scanner module keeps its own settings, separate from the ESPHome firmware. If it was set to another interface (such as USB) or to its other UART, it reads and beeps but sends nothing to the Atom, and no reply comes back to the commands the firmware sends at boot. Reflashing the Atom does not fix this.

Reset the module by scanning setup codes from the [Atomic QRCode2 Base user guide](https://m5stack-doc.oss-cn-shenzhen.aliyuncs.com/536/A133-B_Atomic_QRCode2_Base_Reader_User_Manual-2.5_EN.pdf) (ZBarcode Scanner User Guide v2.5). Scan them in this order. Each one should beep. The number printed under each code in the guide is shown here so you pick the right one.

| Step | Setup code | Printed under the code | Page |
| ---- | ---------- | ---------------------- | ---- |
| 1 | Cancel Disable Programming Barcode | `21784200` | 8 |
| 2 | Restore All Factory Defaults | `327601` | 7 |
| 3 | Serial Communication | `21424000` | 9 |
| 4 | Baud rate 115200 | `2141410B` | 10 |
| 5 | UART Number: UART0 | `21414500` | 12 |

To scan a setup code, press the Atom button (or **Test Manual Scan**) and hold the code in front of the scanner. Then unplug the scanner and plug it back in, and scan a product to check.

If codes still don't arrive, try **UART1** (`21414501`, page 12) instead of step 5.

## Rohlík Barcode integration

Scan a product at home and it lands in your Rohlík cart. Products the integration doesn't know yet are taught from a phone notification, once, and remembered.

Works with every shop of the [Rohlík.cz integration](https://github.com/dvejsada/HA-RohlikCZ): Rohlík.cz, Knuspr.de, Gurkerl.at, Kifli.hu and Sezamo.ro.

### Requirements

- Home Assistant 2025.3 or newer.
- The [Rohlík.cz integration](https://github.com/dvejsada/HA-RohlikCZ) 1.3.0 or newer, installed and set up first.
- A scanner: the [scanner](#the-scanner) above, or anything that calls the `rohlik_barcode.process_barcode` action.
- Optional: the Home Assistant Companion app on your phone, to teach unknown products.

### Installation

Install it from the Marketplace (Home Assistant 2026.11 or newer; HACS on older versions):

[![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=dvejsada&repository=ha-barcode-scanner&category=integration)

Or, in **Settings → Marketplace**, add `https://github.com/dvejsada/ha-barcode-scanner` as a custom repository of type **Integration**, then download **Rohlík Barcode**. To install by hand instead, copy `custom_components/rohlik_barcode` into the `custom_components` folder of your Home Assistant configuration.

Restart Home Assistant. Then add **Rohlík Barcode** under **Settings → Devices & services**, and choose:

- **Rohlík account**: products go to this account's cart, in its shop.
- **Look up unknown barcodes on Open Food Facts**: sends only the barcode of an unknown product to [Open Food Facts](https://world.openfoodfacts.org), to suggest matching products. Turn it off to never contact it.
- **Scanners**: the ESPHome scanners to accept scans from; empty accepts all.
- **Ask about unknown products via**: notify actions such as `mobile_app_your_phone`. Other notify actions (a group, Telegram…) get the question too, but nothing after it: only Companion app phones have the buttons, and only there is the question replaced by the outcome once it's answered.
- **Keep the built-in product list current** (on by default): downloads the latest [built-in list](#sharing-products) from GitHub once a day, so products others shared arrive without updating the integration. Only the public list is downloaded; nothing is sent, but GitHub sees your home's IP address.
- **GitHub token for sharing** and **Share taught products automatically**: optional, see [Sharing products](#sharing-products).

### How it works

Each scan is looked up by barcode **in your account's shop**: Rohlík product numbers differ between shops, and the same number is often a different product in another shop, so a mapping only ever applies to the shop it was made for.

- **Known product**: added to the cart.
- **Unknown product**: your phone gets a notification with up to two matching products, found by the product's name on Open Food Facts (your favourites first). Tap **1** or **2** to remember it and add it to the cart, or tap **Search** and type a name to look again. The notification then says what happened ("Added to the cart", or "Remembered, not added to the cart"). Scanning it again within 15 minutes, before you answer, raises the quantity.

A notification answered more than 15 minutes after the scan remembers the product without adding it, so a late answer never changes a cart you may already have ordered. The same goes for a product scanned while **Add to cart** was off: what counts is the switch at the time of the scan. Unanswered scans expire after 24 hours.

The integration starts with a built-in list of products (Rohlík.cz only, for now), kept current from GitHub daily. What your household teaches it is stored in Home Assistant and takes priority over the built-in list. It is kept when you remove the integration; to use another Rohlík account, choose **Reconfigure** on the integration instead. Products taught for one shop don't carry over to another.

Only barcodes and product numbers are stored. To show product names, the integration asks the shop's public product page for a product's name when it doesn't know it yet, and again after 30 days. That request sends only the product number, without your account or cookies, but from your home's IP address.

#### Entities

| Entity | |
|---|---|
| **Scan** (event) | Fires for every scan; the event type is the result (below). |
| **Pending products** (sensor) | Unknown products waiting to be taught, with the suggested products in the `pending` attribute. |
| **Share taught products** (button) | Prepares a pre-filled GitHub issue that shares what your household taught with everyone. See [Sharing products](#sharing-products). |
| **Add to cart** (switch) | Turn off to stop adding to the cart. Unknown products are still taught, and only remembered. |

#### Results

Each scan fires the event `rohlik_barcode_scan` (and the **Scan** entity) with:

| Field | |
|---|---|
| `result` | `added`, `add_failed`, `unknown`, `linked` (taught without adding), `ignored`, `paused`, `invalid` (not a product barcode), `unsupported` (in-store or coupon code) |
| `reason` | for `add_failed`: `refused` (the shop didn't add it: out of stock, not sold, or the request to the shop failed), `account_unavailable` (the Rohlík account is not loaded), `timeout` (no answer within a minute: it may well be in the cart, check before scanning again), `error` |
| `barcode`, `ean`, `shop` | the scan |
| `product_id`, `product_name`, `quantity` | when known |
| `source` | `scan`, `action` or `teaching` |

The **Scan** entity's history is recorded like any other entity's, so it is a log of what your household scanned. Exclude `event.rohlik_barcode_scan` from the [recorder](https://www.home-assistant.io/integrations/recorder/) if you don't want that. Codes that aren't product barcodes (a Wi-Fi QR code, say) are reported without their content.

#### Actions

| Action | |
|---|---|
| `rohlik_barcode.process_barcode` | Handle a barcode as if it was scanned, with a `quantity`. |
| `rohlik_barcode.link` | Remember a barcode as a product ID: the number in the product's address on the shop's website (`…/1462148-miil-maslo-82`). Set `add_to_cart` to also add it. |
| `rohlik_barcode.block` | Ignore a barcode from now on, e.g. a product the shop doesn't sell. |
| `rohlik_barcode.unlink` | Forget the household's link or block for a barcode. |
| `rohlik_barcode.share` | Like the **Share taught products** button, but returns the link and the list. `include_conflicts` also shares barcodes the built-in list maps to another product; `exclude` leaves barcodes out. |

### Feedback examples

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

### Sharing products

Products your household teaches can be added to the built-in list, so everyone gets them. Three ways, from most to least manual:

**With a link** (no setup):

1. Press **Share taught products** (on the Rohlík Barcode device). A notification lists the products to share and a link.
2. Open the link in a browser. It opens a GitHub issue with one line per product, `<shop> <barcode> <product number>`, already filled in. Only these go into it: no names, account or Home Assistant data. Delete any line you don't want to share, or that is a substitute rather than the exact product, and send it from your GitHub account. **The issue is public**, so anyone can see which products you shared.

**With a GitHub token**: set **GitHub token for sharing** in the options of Rohlík Barcode. **Share taught products** then creates the issue itself, under your GitHub account, and a notification links to it. Nothing else changes: the issue holds the same lines and is just as public, so press the button only when every product you taught is exactly the product, not a substitute.

**Automatically**: also turn on **Share taught products automatically**. Ten minutes after a product is taught (later ones restart the wait, so products taught together share one issue), the integration creates the issue for you, and confirms for you that each product is exactly the one scanned. Right after you turn it on, it also shares every product taught earlier and not shared yet, so leave it off if your household taught substitutes. Products are marked shared only once GitHub created the issue; a failed share shows a notification and is tried again with the next product taught, or the next day. While it is on, the `rohlik_barcode.share` action only previews: it doesn't mark products shared.

The token is stored in Home Assistant like other integration settings. Saving it checks only that GitHub accepts it, not that it may create issues here. Create it on GitHub under **Settings → Developer settings → Personal access tokens**:

- If you can write to this repository: a **fine-grained** token for `dvejsada/ha-barcode-scanner` only, with **Issues: Read and write**.
- Everyone else: GitHub's fine-grained tokens can't create issues in other people's repositories, so it takes a **classic** token with the `public_repo` scope. That scope allows much more than issues (changes to all your public repositories), so prefer the link if that's too much.

What happens after the issue is sent:

1. A bot checks that each product number exists in its shop and comments with the product names and links.
2. A maintainer reviews it and accepts it. Issues from people who can write to the repository are accepted as soon as the check passes.
3. The products go into the built-in list. Installations that keep the list current get them within a day; the others with the next release.

Products whose barcode the built-in list maps to another product are left out, because a household often maps a barcode to a substitute on purpose; the `rohlik_barcode.share` action can include them. Each press gives the next products, in a notification of its own; products already shared aren't offered again for 60 days (`include_shared` on the action offers them again).

You can also fill in the [Add products form](https://github.com/dvejsada/ha-barcode-scanner/issues/new?template=add-products.yml) by hand, with the product number from the product's address on the shop's website. To report a wrong built-in product, use the same form with `-` instead of a product number: `cz 8595643813046 -`.

The built-in list is `custom_components/rohlik_barcode/data/products.json`: one row per barcode, with a product number for each shop, and no names:

```json
{"ean": "8595643813046", "shops": {"cz": 1462148}}
```

Maintainers: see [CONTRIBUTING.md](CONTRIBUTING.md) for how issues are accepted.

### Development

```sh
pip install -r requirements_test.txt
pytest
```

`scripts/products.py` checks and applies "Add products" issues for the GitHub workflows. It uses only the Python standard library.
