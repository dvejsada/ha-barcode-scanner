"""Barcode normalisation and the built-in database file."""

from __future__ import annotations

import json

import pytest

from custom_components.rohlik_barcode.barcode import BarcodeKind, gtin_check_digit_valid, normalize
from custom_components.rohlik_barcode.database import BUILTIN_PATH, load_builtin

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
    """Each row: valid unrestricted EAN, known shops, integer IDs, names; no duplicates."""
    data = json.loads(BUILTIN_PATH.read_text(encoding="utf-8"))
    eans = [row["ean"] for row in data["products"]]
    assert len(eans) == len(set(eans))
    assert eans == sorted(eans)
    for row in data["products"]:
        assert normalize(row["ean"]).kind is BarcodeKind.EAN, row["ean"]
        assert normalize(row["ean"]).ean == row["ean"]
        assert gtin_check_digit_valid(row["ean"])
        assert row["shops"] and set(row["shops"]) <= SHOPS
        for product in row["shops"].values():
            assert isinstance(product["id"], int) and product["id"] > 0
            assert product["name"]
    assert load_builtin()["cz"]["8595643813046"].id == 1462148
