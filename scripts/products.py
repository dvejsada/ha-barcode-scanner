#!/usr/bin/env python3
"""Check and apply contributions to the built-in product list.

Used by the GitHub workflows in .github/workflows/products-*.yml. Standard
library only: it runs without installing anything, so a write-token job never
runs third-party code.

    products.py check    # an issue: write the bot comment and the result label
    products.py apply    # an accepted issue: update products.json
    products.py recheck  # every built-in ID: report the ones gone or archived

The issue body is read from the event file ($GITHUB_EVENT_PATH), never from
the workflow's expressions.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import time
from types import ModuleType
from typing import Any
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
INTEGRATION = ROOT / "custom_components" / "rohlik_barcode"
BUILTIN_PATH = INTEGRATION / "data" / "products.json"
BUILTIN_VERSION = 2


def _load(name: str) -> ModuleType:
    """Load one stdlib-only module of the integration by path.

    Importing the package would run its __init__.py, which needs Home Assistant.
    """
    module_name = f"_rohlik_barcode_{name}"
    if module_name in sys.modules:
        return sys.modules[module_name]
    spec = importlib.util.spec_from_file_location(module_name, INTEGRATION / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module  # dataclasses look their module up
    spec.loader.exec_module(module)
    return module


barcode = _load("barcode")
const = _load("const")

SHOP_DOMAINS: dict[str, str] = const.SHOP_DOMAINS
USER_AGENT = f"RohlikBarcode-ProductCheck/1.0 (+{const.REPOSITORY_URL})"
MAX_LINES = 100
REQUEST_INTERVAL = 0.5  # at most 2 requests a second
# A check this recent may have changed after the maintainer read it.
SETTLE_TIME = timedelta(minutes=2)
LINE_RE = re.compile(r"^(cz|de|at|hu|ro) (\d{8,14}) (\d{1,10}|-)$")
FIELD_HEADING = "### Products"
CONFIRMATIONS = ("exactly this product", "this issue is public")
COMMENT_MARKER = "<!-- products-check -->"
HASH_RE = re.compile(r"<!-- products-sha256: ([0-9a-f]{64}) -->")

# Line statuses against the built-in list
NEW = "new"
ALREADY_THERE = "already there"
CONFLICT = "conflict"
REMOVE = "remove"
NOTHING_TO_REMOVE = "nothing to remove"

# Product page checks
OK = "ok"
ARCHIVED = "archived"
NOT_FOUND = "not found"
BLOCKED = "blocked"
UNCHECKED = "unchecked"

# Maintainer labels
LABEL_ACCEPTED = "accepted"
LABEL_REPLACE = "replace"
LABEL_INCLUDE_ARCHIVED = "include-archived"
LABEL_TRUST_UNCHECKED = "trust-unchecked"
LABEL_VALID = "products-valid"
LABEL_INVALID = "products-invalid"


@dataclass(frozen=True)
class Check:
    """What the shop's product page says about an ID."""

    result: str
    name: str | None = None
    slug: str | None = None


@dataclass
class Line:
    """One valid line of an issue."""

    number: int
    shop: str
    ean: str
    product_id: int | None  # None: remove
    builtin_id: int | None = None
    status: str = ""
    check: Check | None = None

    @property
    def text(self) -> str:
        return f"{self.shop} {self.ean} {self.product_id if self.product_id is not None else '-'}"


@dataclass
class Report:
    """The checked issue."""

    lines: list[Line] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)  # never contain issue text

    @property
    def digest(self) -> str:
        """SHA-256 of the normalised lines, so an accepted issue is the checked one."""
        return hashlib.sha256("\n".join(line.text for line in self.lines).encode()).hexdigest()

    @property
    def valid(self) -> bool:
        if self.errors or not self.lines:
            return False
        for line in self.lines:
            if line.status == CONFLICT:
                return False
            if line.status == NEW and (line.check is None or line.check.result not in (OK, ARCHIVED)):
                return False
        return True


# The built-in list


def load_builtin(path: Path = BUILTIN_PATH) -> dict[str, Any]:
    """Read products.json."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("version") != BUILTIN_VERSION:
        raise ValueError(f"{path.name} is not version {BUILTIN_VERSION}")
    return data


def builtin_ids(data: dict[str, Any]) -> dict[tuple[str, str], int]:
    """{(shop, ean): id}."""
    return {
        (shop, row["ean"]): int(product_id)
        for row in data["products"]
        for shop, product_id in row["shops"].items()
    }


def dump_builtin(data: dict[str, Any]) -> str:
    """The canonical products.json text: one row per line, sorted by EAN and shop."""
    rows = sorted(
        (
            {"ean": row["ean"], "shops": {s: int(i) for s, i in sorted(row["shops"].items())}}
            for row in data["products"]
            if row["shops"]
        ),
        key=lambda row: row["ean"],
    )
    body = ",\n".join("    " + json.dumps(row, ensure_ascii=False) for row in rows)
    return f'{{\n  "version": {BUILTIN_VERSION},\n  "products": [\n{body}\n  ]\n}}\n'


def validate_builtin(data: dict[str, Any]) -> list[str]:
    """Problems in products.json; empty if it is valid."""
    problems = []
    eans = [row["ean"] for row in data["products"]]
    if len(eans) != len(set(eans)):
        problems.append("duplicate EANs")
    if eans != sorted(eans):
        problems.append("not sorted by EAN")
    for row in data["products"]:
        code = barcode.normalize(row["ean"])
        if code.kind is not barcode.BarcodeKind.EAN or code.ean != row["ean"]:
            problems.append(f"{row['ean']}: not a normalised product EAN")
        if not row["shops"] or not set(row["shops"]) <= set(SHOP_DOMAINS):
            problems.append(f"{row['ean']}: unknown or no shops")
        for product_id in row["shops"].values():
            if not isinstance(product_id, int) or isinstance(product_id, bool) or product_id <= 0:
                problems.append(f"{row['ean']}: product IDs must be positive integers")
    return problems


# Issues


def products_field(body: str) -> list[str] | None:
    """The lines of the form's Products field, or None if there is none."""
    lines = body.replace("\r\n", "\n").split("\n")
    try:
        start = next(i for i, line in enumerate(lines) if line.strip() == FIELD_HEADING)
    except StopIteration:
        return None
    # The section ends at the next heading, but not inside the code block the
    # form renders the field in: a heading-like line there is an (invalid) line.
    section: list[str] = []
    in_block = False
    for line in lines[start + 1 :]:
        if line.strip().startswith("```"):
            in_block = not in_block
            continue
        if not in_block and line.startswith("### "):
            break
        section.append(line)
    return [stripped for line in section if (stripped := line.strip()) and stripped != "_No response_"]


def confirmed(body: str) -> bool:
    """Both required checkboxes are ticked."""
    ticked = [
        line.lower() for line in body.splitlines() if line.strip().lower().startswith("- [x]")
    ]
    return all(any(text in line for line in ticked) for text in CONFIRMATIONS)


def parse(body: str, builtin: dict[tuple[str, str], int]) -> Report:
    """Validate the issue's lines and compare them with the built-in list."""
    report = Report()
    raw = products_field(body)
    if raw is None or not raw:
        report.errors.append("The Products field is missing or empty.")
        return report
    if len(raw) > MAX_LINES:
        report.errors.append(f"More than {MAX_LINES} lines: split them into several issues.")
        return report
    if not confirmed(body):
        report.errors.append("Both confirmation boxes must be ticked.")
    seen: set[tuple[str, str]] = set()
    for number, text in enumerate(raw, start=1):
        match = LINE_RE.match(text)
        if match is None:
            report.errors.append(f"Line {number} is not `<shop> <barcode> <product id>` or `<shop> <barcode> -`.")
            continue
        shop, raw_ean, raw_id = match.groups()
        code = barcode.normalize(raw_ean)
        if code.kind is not barcode.BarcodeKind.EAN or code.ean is None:
            report.errors.append(f"Line {number}: the barcode is not a valid product EAN.")
            continue
        if (shop, code.ean) in seen:
            report.errors.append(f"Line {number}: the same barcode appears twice for this shop.")
            continue
        seen.add((shop, code.ean))
        product_id = None if raw_id == "-" else int(raw_id)
        if product_id == 0:
            report.errors.append(f"Line {number}: the product ID must not be 0.")
            continue
        line = Line(number, shop, code.ean, product_id, builtin.get((shop, code.ean)))
        if product_id is None:
            line.status = REMOVE if line.builtin_id is not None else NOTHING_TO_REMOVE
        elif line.builtin_id is None:
            line.status = NEW
        elif line.builtin_id == product_id:
            line.status = ALREADY_THERE
        else:
            line.status = CONFLICT
        report.lines.append(line)
    return report


# The shops


def fetch_product(shop: str, product_id: int) -> Check:
    """Ask the shop's public product page whether an ID exists."""
    url = f"https://{SHOP_DOMAINS[shop]}/api/v1/products/{product_id}"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        if err.code == 404:
            return Check(NOT_FOUND)
        if err.code == 403:
            return Check(BLOCKED)
        return Check(UNCHECKED)
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return Check(UNCHECKED)
    if not isinstance(data, dict) or data.get("id") != product_id:
        return Check(UNCHECKED)
    name = data.get("name") if isinstance(data.get("name"), str) else None
    slug = data.get("slug") if isinstance(data.get("slug"), str) else None
    return Check(ARCHIVED if data.get("archived") else OK, name, slug)


def check_lines(
    report: Report,
    fetch: Callable[[str, int], Check] = fetch_product,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Look up the product IDs of lines that would add or change a row."""
    first = True
    for line in report.lines:
        if line.product_id is None or line.status == ALREADY_THERE:
            continue
        if not first:
            sleep(REQUEST_INTERVAL)
        first = False
        line.check = fetch(line.shop, line.product_id)


# Output


def _escape(text: str) -> str:
    """Make shop-provided text inert in markdown: no links, mentions or HTML."""
    text = re.sub(r"[\x00-\x1f]", " ", text)[:120]
    for char in "\\`*_[]()<>|#!~":
        text = text.replace(char, f"\\{char}")
    return text.replace("@", "@​")


def product_url(line: Line) -> str | None:
    """The product's page on its shop."""
    if line.product_id is None:
        return None
    base = f"https://{SHOP_DOMAINS[line.shop]}/{line.product_id}"
    if line.check is not None and line.check.slug and re.fullmatch(r"[a-z0-9-]{1,120}", line.check.slug):
        return f"{base}-{line.check.slug}"
    return base


def table(report: Report) -> str:
    """The lines as a markdown table (validated tokens and escaped names only)."""
    rows = [
        "| Line | Shop | Barcode | Product | Status | Check | Name on the shop |",
        "|---:|---|---|---|---|---|---|",
    ]
    for line in report.lines:
        url = product_url(line)
        product = f"[{line.product_id}]({url})" if url else "–"
        check = line.check.result if line.check else "–"
        name = _escape(line.check.name) if line.check and line.check.name else "–"
        status = line.status if line.builtin_id is None or line.status != CONFLICT else f"conflict (now {line.builtin_id})"
        rows.append(f"| {line.number} | {line.shop} | {line.ean} | {product} | {status} | {check} | {name} |")
    return "\n".join(rows)


def render_comment(report: Report) -> str:
    """The bot comment."""
    parts = [COMMENT_MARKER, "## Product check", ""]
    if report.errors:
        parts += ["**Problems:**", "", *(f"- {error}" for error in report.errors), ""]
    if report.lines:
        parts += [table(report), ""]
    if report.valid:
        parts.append("Every line can be accepted. A maintainer reviews the names and adds `accepted`.")
    else:
        parts.append(
            "Not every line can be accepted as it is. Edit the issue to fix it, and it is checked again. "
            "Maintainers: `replace` takes conflicting IDs, `include-archived` takes archived products, "
            "`trust-unchecked` takes lines the shop couldn't confirm; add them before `accepted`."
        )
    parts += ["", f"<!-- products-sha256: {report.digest} -->"]
    return "\n".join(parts) + "\n"


def apply(data: dict[str, Any], report: Report, labels: set[str]) -> tuple[list[Line], list[Line]]:
    """Change the built-in list as the issue and the maintainer's labels allow.

    Return the lines applied and the lines skipped.
    """
    rows = {row["ean"]: row for row in data["products"]}
    applied: list[Line] = []
    skipped: list[Line] = []
    for line in report.lines:
        if line.status == REMOVE:
            rows[line.ean]["shops"].pop(line.shop, None)
            applied.append(line)
            continue
        if line.status not in (NEW, CONFLICT) or line.product_id is None:
            skipped.append(line)
            continue
        result = line.check.result if line.check else UNCHECKED
        allowed = (
            result == OK
            or (result == ARCHIVED and LABEL_INCLUDE_ARCHIVED in labels)
            or (result in (BLOCKED, UNCHECKED) and LABEL_TRUST_UNCHECKED in labels)
        )
        if not allowed or (line.status == CONFLICT and LABEL_REPLACE not in labels):
            skipped.append(line)
            continue
        rows.setdefault(line.ean, {"ean": line.ean, "shops": {}})["shops"][line.shop] = line.product_id
        applied.append(line)
    data["products"] = sorted((row for row in rows.values() if row["shops"]), key=lambda row: row["ean"])
    return applied, skipped


# Commands


def _event(path: str | None = None) -> dict[str, Any]:
    """The event, or a file holding {"issue": ...} fetched by the workflow."""
    return json.loads(Path(path or os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _output(**values: Any) -> None:
    if path := os.environ.get("GITHUB_OUTPUT"):
        with open(path, "a", encoding="utf-8") as file:
            for key, value in values.items():
                file.write(f"{key}={value}\n")


def command_check(args: argparse.Namespace) -> int:
    issue = _event()["issue"]
    report = parse(issue.get("body") or "", builtin_ids(load_builtin()))
    # Valid lines are looked up even if others have problems, so all show at once.
    check_lines(report)
    Path(args.comment).write_text(render_comment(report), encoding="utf-8")
    _output(label=LABEL_VALID if report.valid else LABEL_INVALID, sha=report.digest)
    return 0


def command_apply(args: argparse.Namespace) -> int:
    event = _event(args.event)
    issue = event["issue"]
    labels = {label["name"] for label in issue.get("labels", [])}
    data = load_builtin()
    report = parse(issue.get("body") or "", builtin_ids(data))
    checked = Path(args.checked_comment).read_text(encoding="utf-8") if args.checked_comment else ""
    expected = HASH_RE.findall(checked)
    if report.errors or not expected or expected[-1] != report.digest:
        Path(args.message).write_text(
            "Not accepted: the issue changed after it was checked, or it has problems. "
            "Wait for the new check, review it, and add `accepted` again.\n",
            encoding="utf-8",
        )
        return 3
    if args.checked_at and _now() - datetime.fromisoformat(args.checked_at.replace("Z", "+00:00")) < SETTLE_TIME:
        Path(args.message).write_text(
            "Not accepted: the check changed moments ago, perhaps after you read it. "
            "Review it, and add `accepted` again.\n",
            encoding="utf-8",
        )
        return 3
    check_lines(report)
    applied, skipped = apply(data, report, labels)
    if not applied:
        Path(args.message).write_text("Not accepted: no line can be applied with these labels.\n", encoding="utf-8")
        return 3
    if problems := validate_builtin(data):
        Path(args.message).write_text("Not accepted: the result would be invalid.\n", encoding="utf-8")
        print("\n".join(problems), file=sys.stderr)
        return 3
    BUILTIN_PATH.write_text(dump_builtin(data), encoding="utf-8")
    number = issue["number"]
    body = [
        f"Adds the products from #{number}: {len(applied)} line(s) applied, {len(skipped)} skipped.",
        "",
        "Check each product page against the barcode before merging.",
        "",
        table(Report(lines=applied)),
        "",
        f"Closes #{number}",
    ]
    Path(args.pr_body).write_text("\n".join(body) + "\n", encoding="utf-8")
    _output(applied=len(applied), skipped=len(skipped))
    return 0


def command_recheck(args: argparse.Namespace) -> int:
    data = load_builtin()
    report = Report(
        lines=[
            Line(0, shop, ean, product_id, product_id, ALREADY_THERE)
            for (shop, ean), product_id in sorted(builtin_ids(data).items())
        ]
    )
    for number, line in enumerate(report.lines, start=1):
        if number > 1:
            time.sleep(REQUEST_INTERVAL)
        assert line.product_id is not None
        line.check = fetch_product(line.shop, line.product_id)
        line.number = number
    gone = [line for line in report.lines if line.check and line.check.result in (NOT_FOUND, ARCHIVED)]
    unchecked = [line for line in report.lines if line.check and line.check.result in (BLOCKED, UNCHECKED)]
    if gone:
        text = [
            "These built-in products are gone from their shop or no longer sold. "
            "Check them, and remove or correct them with the Add products form.",
            "",
            table(Report(lines=gone)),
        ]
        if unchecked:
            text += ["", f"{len(unchecked)} more couldn't be checked this time."]
        Path(args.report).write_text("\n".join(text) + "\n", encoding="utf-8")
    _output(problems=len(gone), unchecked=len(unchecked))
    if report.lines and len(unchecked) * 2 > len(report.lines):
        # Most requests failed: the shop is blocking or down, so the result says nothing.
        print(f"{len(unchecked)} of {len(report.lines)} products couldn't be checked.", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check")
    check.add_argument("--comment", required=True)
    check.set_defaults(func=command_check)
    accept = commands.add_parser("apply")
    accept.add_argument("--checked-comment", required=True)
    accept.add_argument("--pr-body", required=True)
    accept.add_argument("--message", required=True)
    accept.add_argument("--checked-at", help="when the check comment last changed (ISO 8601)")
    accept.add_argument("--event", help='a JSON file {"issue": ...} to use instead of the event')
    accept.set_defaults(func=command_apply)
    recheck = commands.add_parser("recheck")
    recheck.add_argument("--report", required=True)
    recheck.set_defaults(func=command_recheck)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
