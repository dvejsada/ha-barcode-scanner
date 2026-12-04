"""Text sensor that reads barcodes from an M5Stack Atomic QRCode2 Base over UART."""

import esphome.codegen as cg

CODEOWNERS = ["@dvejsada"]

uart_readline_ns = cg.esphome_ns.namespace("uart_readline")
