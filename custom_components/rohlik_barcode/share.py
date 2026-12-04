"""Sharing taught products: a pre-filled GitHub issue for the built-in list.

Only shop codes, barcodes and product IDs go into the link. The household
sends the issue itself, from its own GitHub account, after reviewing it.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import quote, urlencode

from .const import (
    SHARE_AGAIN_AFTER,
    SHARE_FIELD,
    SHARE_ISSUE_URL,
    SHARE_MAX_LINES,
    SHARE_SAME_BATCH,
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
    def url(self) -> str | None:
        """The pre-filled issue link, or None when there is nothing to share."""
        if not self.items:
            return None
        count = len(self.items)
        title = f"Add {count} product{'s' if count != 1 else ''}"
        query = urlencode(
            {"template": SHARE_TEMPLATE, "title": title, SHARE_FIELD: "\n".join(self.lines)},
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
    Mappings shared in the last 60 days are skipped, except that pressing again
    within an hour returns the same batch.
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

    if not include_shared:
        recent = [m for m in offered if m.shared is not None and now - m.shared <= SHARE_SAME_BATCH]
        if recent:
            rest = [m for m in offered if m.shared is None or now - m.shared >= SHARE_AGAIN_AFTER]
            return ShareBatch(recent[:SHARE_MAX_LINES], len(rest))

    eligible = [
        m
        for m in offered
        if include_shared or m.shared is None or now - m.shared >= SHARE_AGAIN_AFTER
    ]
    return ShareBatch(eligible[:SHARE_MAX_LINES], max(0, len(eligible) - SHARE_MAX_LINES))
