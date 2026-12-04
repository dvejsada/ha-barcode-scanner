"""Barcode normalisation and the built-in database file."""

from __future__ import annotations

import json

import pytest

from custom_components.rohlik_barcode.barcode import BarcodeKind, gtin_check_digit_valid, normalize
from custom_components.rohlik_barcode.database import BUILTIN_PATH, load_builtin

from .products_script import products_script

SHOPS = {"cz", "de", "at", "hu", "ro"}


@pytest.mark.parametrize(
    ("raw", "kind", "ean"),
    [
        ("8595643813046", BarcodeKind.EAN, "8595643813046"),
        (" 8595643813046\r\n", BarcodeKind.EAN, "8595643813046"),
        ("85955790", BarcodeKind.EAN, "85955790"),
        ("036000291452", BarcodeKind.EAN, "0036000291452"),  # UPC-A
        ("08595643813046", BarcodeKind.EAN, "8595643813046"),  # GTIN-14 with leading 0
        ("18595643813043", BarcodeKind.INVALID, None),  # case pack (indicator 1)
        ("8595643813047", BarcodeKind.INVALID, None),  # bad check digit
        ("2900001012348", BarcodeKind.UNSUPPORTED, "2900001012348"),  # in-store, weight
        ("0212345678909", BarcodeKind.UNSUPPORTED, "0212345678909"),  # UPC-A number system 2
        ("9912345678909", BarcodeKind.UNSUPPORTED, "9912345678909"),  # coupon
        ("20123451", BarcodeKind.UNSUPPORTED, "20123451"),  # restricted EAN-8
        ("https://example.com/01/08595643813046", BarcodeKind.INVALID, None),
        ("RHB:QTY:2", BarcodeKind.INVALID, None),
        ("８５９５６４３８１３０４６", BarcodeKind.INVALID, None),  # full-width digits
        ("", BarcodeKind.INVALID, None),
    ],
)
def test_normalize(raw: str, kind: BarcodeKind, ean: str | None) -> None:
    """Formats the scanner can send are told apart by length and check digit."""
    result = normalize(raw)
    assert result.kind is kind
    assert result.ean == ean


def test_builtin_file_is_valid() -> None:
    """Valid, unrestricted EANs; known shops; integer IDs; no names; canonical layout."""
    problems = products_script.validate_builtin(products_script.load_builtin())
    assert problems == []
    text = BUILTIN_PATH.read_text(encoding="utf-8")
    assert text == products_script.dump_builtin(json.loads(text))
    assert "name" not in text
    assert load_builtin()["cz"]["8595643813046"] == 1462148
