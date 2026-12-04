"""Barcode normalisation.

The ESPHome scanner sends plain text with no symbology information, so only
formats that can be told apart by length and check digit are accepted.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class BarcodeKind(StrEnum):
    """What a scanned code turned out to be."""

    EAN = "ean"
    UNSUPPORTED = "unsupported"
    INVALID = "invalid"


@dataclass(frozen=True, slots=True)
class Barcode:
    """A normalised scan."""

    kind: BarcodeKind
    raw: str
    ean: str | None = None


# EAN-13 prefixes for in-store (variable measure), coupon and restricted codes.
# They do not identify one product, so they cannot be mapped.
_RESTRICTED_EAN13 = ("2", "02", "04", "05", "98", "99")
_RESTRICTED_EAN8 = ("0", "2")


def gtin_check_digit_valid(code: str) -> bool:
    """Return True if the last digit is the GTIN check digit of the rest."""
    body, check = code[:-1], int(code[-1])
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return (10 - total % 10) % 10 == check


def normalize(raw: str) -> Barcode:
    """Normalise a scanned code to an EAN-13 or EAN-8."""
    code = "".join(ch for ch in raw if ch.isprintable() and not ch.isspace())
    if not (code.isascii() and code.isdigit()):
        return Barcode(BarcodeKind.INVALID, raw)

    if len(code) == 14 and code.startswith("0"):
        code = code[1:]
    elif len(code) == 12:
        code = "0" + code
    if len(code) not in (8, 13) or not gtin_check_digit_valid(code):
        return Barcode(BarcodeKind.INVALID, raw)

    restricted = _RESTRICTED_EAN13 if len(code) == 13 else _RESTRICTED_EAN8
    if code.startswith(restricted):
        return Barcode(BarcodeKind.UNSUPPORTED, raw, code)
    return Barcode(BarcodeKind.EAN, raw, code)
