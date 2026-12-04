## Home Assistant Barcode Scanner
ESPHome based barcode scanner for Home Assistant. No soldering or 3D printing required! Just put the two parts below together and adopt the device in the ESPHome Device Builder using the provided `esphome_barcode_scanner.yaml` file.

## Installation

1. Plug the Atom Lite into the Atomic QRCode2 Base.
2. In the ESPHome Device Builder, create a device and replace its configuration with [`esphome_barcode_scanner.yaml`](esphome_barcode_scanner.yaml). Keep the `api` encryption key and `ota` password the builder generated for you.
3. Make sure `wifi_ssid` and `wifi_password` exist in your ESPHome secrets.
4. Install. The `uart_readline` component is downloaded from this repository automatically. If you prefer a local copy, copy `esphome/custom_components` into the `esphome` folder of your Home Assistant `config/` folder and switch `external_components` to the commented-out `local` source.

## Adding scans to a Rohlík cart

The [Rohlík Barcode](rohlik_barcode/README.md) integration in this repository adds each scanned product to your Rohlík.cz (or Knuspr.de, Gurkerl.at, Kifli.hu, Sezamo.ro) cart, and asks on your phone about products it doesn't know yet.

## Usage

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

### `uart_readline` options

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

## Components

### Atom Lite

| Image       | Description |
| ----------- | ----------- |
| ![Atom Lite](https://shop.m5stack.com/cdn/shop/products/1_2_c215b5d9-d41a-4ab8-ad54-b2531930f075_1200x1200.jpg?v=1655692122)     | Atom-Lite is a very compact development board in the M5Stack development kit series, with a size of only 24.0 x 24.0 mm, providing more GPIO for user customization, making it very suitable for embedded smart hardware development. The main controller uses the ESP32-PICO-D4 solution, integrates a Wi-Fi module, has a built-in 3D antenna, and features 4 MB of SPI flash, providing Infra-Red, RGB Led, button, and GROVE/HY2.0 interfaces. The onboard USB Type-C interface allows for quick program upload and download, and there is an M2 screw hole on the back for fixing.     |

[Atom Lite](https://docs.m5stack.com/en/core/ATOM%20Lite)

### Atomic QRCode2 Base

| Image       | Description |
| ----------- | ----------- |
| ![Atomic QRCode2 Base](https://shop.m5stack.com/cdn/shop/files/1_931d997c-42e2-4f0c-bd14-bfc723c97898_1200x1200.webp?v=1718936666)      | Atomic QRCode2 Base is a 1D/2D code scanning base designed specifically for the ATOM series hosts. It supports three types of 2D codes and eight types of 1D codes that are mainstream in the market. The base is equipped with a buzzer and a fill light LED, providing sound prompts in different states and assisting with focus and aiming through a red LED. The module uses TTL for communication, allowing easy data transmission via a serial port. You can use the ESP32 built into the M5Atom host to transmit scanned data to the receiving end for processing, either wired or wirelessly. The back of the base is equipped with magnets, M3 screw holes, and LEGO-compatible holes, offering multiple installation options. It is suitable for logistics, retail, manufacturing, and other fields.   |


[Atomic QRCode2 Base](https://docs.m5stack.com/en/atom/Atomic%20QRCode2%20Base)

The scanner command reference is in the [Atomic QRCode2 Base protocol manual](https://m5stack-doc.oss-cn-shenzhen.aliyuncs.com/536/Atomic-QRCode2-Base-Protocol-EN.pdf).
