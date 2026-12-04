"""scripts/products.py, loaded by path (it is not a package)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys

_PATH = Path(__file__).resolve().parent.parent / "scripts" / "products.py"
_spec = importlib.util.spec_from_file_location("products_script", _PATH)
assert _spec is not None and _spec.loader is not None
products_script = importlib.util.module_from_spec(_spec)
sys.modules["products_script"] = products_script
_spec.loader.exec_module(products_script)
