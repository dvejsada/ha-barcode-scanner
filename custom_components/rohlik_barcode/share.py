"""Sharing taught products: a GitHub issue for the built-in list.

Only shop codes, barcodes and product IDs go into the issue. The household
sends it from its own GitHub account: from a pre-filled link after reviewing
it, or with its token, by the integration.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import quote, urlencode

from .const import (
    SHARE_AGAIN_AFTER,
    SHARE_CONFIRMATIONS,
    SHARE_FIELD,
    SHARE_ISSUE_URL,
    SHARE_MAX_LINES,
    SHARE_TEMPLATE,
)
from .database import Builtin, Mapping


@dataclass(frozen=True, slots=True)
class ShareBatch:
    """The mappings in one share link."""

    items: list[Mapping]
    remaining: int

    @property
    def lines(self) -> list[str]:
        """The issue's lines: `<shop> <ean> <id>`."""
        return [f"{m.shop} {m.ean} {m.product_id}" for m in self.items]

    @property
    def title(self) -> str:
        """The issue's title."""
        count = len(self.items)
        return f"Add {count} product{'s' if count != 1 else ''}"

    @property
    def body(self) -> str:
        """The issue's text, as the Add products form writes it, both boxes ticked."""
        lines = "\n".join(self.lines)
        confirmations = "\n".join(f"- [X] {text}" for text in SHARE_CONFIRMATIONS)
        return (
            f"### Products\n\n```text\n{lines}\n```\n\n"
            f"### Confirmation\n\n{confirmations}\n\n"
            "_Shared by the Rohlík Barcode integration._\n"
        )

    @property
    def url(self) -> str | None:
        """The pre-filled issue link, or None when there is nothing to share."""
        if not self.items:
            return None
        query = urlencode(
            {"template": SHARE_TEMPLATE, "title": self.title, SHARE_FIELD: "\n".join(self.lines)},
            quote_via=quote,
        )
        return f"{SHARE_ISSUE_URL}?{query}"


def select(
    mappings: Iterable[Mapping],
    builtin: Builtin,
    now: datetime,
    *,
    include_conflicts: bool = False,
    include_shared: bool = False,
    exclude: Iterable[str] = (),
) -> ShareBatch:
    """Choose the household mappings worth sharing.

    A mapping is offered if the built-in list lacks its (shop, EAN). If the
    built-in list has another ID it is a conflict: a household often maps a
    barcode to a substitute on purpose, so conflicts are only offered on request.
    Mappings shared in the last 60 days are skipped, so each call gives the next
    batch; `include_shared` offers them again.
    """
    excluded = set(exclude)
    offered: list[Mapping] = []
    for mapping in mappings:
        if mapping.ean in excluded:
            continue
        builtin_id = builtin.get(mapping.shop, {}).get(mapping.ean)
        if builtin_id == mapping.product_id:
            continue  # already in the built-in list
        if builtin_id is not None and not include_conflicts:
            continue
        offered.append(mapping)

    eligible = [
        m
        for m in offered
        if include_shared or m.shared is None or now - m.shared >= SHARE_AGAIN_AFTER
    ]
    return ShareBatch(eligible[:SHARE_MAX_LINES], max(0, len(eligible) - SHARE_MAX_LINES))
