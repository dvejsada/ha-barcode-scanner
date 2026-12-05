"""scripts/products.py: checking and applying "Add products" issues."""

from __future__ import annotations

import io
import json
from typing import Any
from unittest.mock import patch
import urllib.error

import pytest

from .products_script import products_script as ps

BUTTER = "8595643813046"  # built in: cz 1462148
NEW_EAN = "4006381333931"
OTHER_EAN = "5449000000996"


def body(*lines: str, confirm: bool = True, raw: str | None = None) -> str:
    """An issue body as GitHub renders the form."""
    tick = "X" if confirm else " "
    products = raw if raw is not None else "\n".join(lines)
    return (
        "### Products\n\n```text\n" + products + "\n```\n\n### Confirmation\n\n"
        f"- [{tick}] Each barcode is exactly this product (same size and variant), not a substitute.\n"
        f"- [{tick}] I understand this issue is public.\n"
    )


def builtin() -> dict[tuple[str, str], int]:
    return ps.builtin_ids(ps.load_builtin())


def ok(name: str = "Product", slug: str = "product") -> Any:
    return ps.Check(ps.OK, name, slug)


def test_parse_statuses() -> None:
    report = ps.parse(
        body(
            f"cz {NEW_EAN} 111",
            f"cz {BUTTER} 1462148",
            f"cz {BUTTER[:-1]}7 5",  # wrong check digit
            f"de {BUTTER} 222",
            f"at {OTHER_EAN} -",
        ),
        builtin(),
    )
    assert [(line.number, line.status) for line in report.lines] == [
        (1, ps.NEW),
        (2, ps.ALREADY_THERE),
        (4, ps.NEW),
        (5, ps.NOTHING_TO_REMOVE),
    ]
    assert report.errors == ["Line 3: the barcode is not a valid product EAN."]
    report = ps.parse(body(f"cz {BUTTER} 999", f"cz 8594003963759 -"), builtin())
    assert [line.status for line in report.lines] == [ps.CONFLICT, ps.REMOVE]
    assert report.lines[0].builtin_id == 1462148


def test_parse_rejects_bad_input() -> None:
    assert ps.parse(body(confirm=False, raw=f"cz {NEW_EAN} 1"), builtin()).errors == [
        "Both confirmation boxes must be ticked."
    ]
    assert ps.parse(body(raw="_No response_"), builtin()).errors == [
        "The Products field is missing or empty."
    ]
    assert "More than 100" in ps.parse(body(*[f"cz {NEW_EAN} {i}" for i in range(1, 102)]), builtin()).errors[0]
    report = ps.parse(body(f"cz {NEW_EAN} 1", f"cz {NEW_EAN} 2", f"xx {NEW_EAN} 1", f"cz {NEW_EAN} 0"), builtin())
    assert report.errors == [
        "Line 2: the same barcode appears twice for this shop.",
        "Line 3 is not `<shop> <barcode> <product id>` or `<shop> <barcode> -`.",
        "Line 4: the same barcode appears twice for this shop.",
    ]
    # UPC-A is normalised to EAN-13 before comparing.
    report = ps.parse(body("cz 036000291452 5"), builtin())
    assert report.lines[0].ean == "0036000291452"


def test_untrusted_text_is_never_echoed() -> None:
    """Bad lines are reported by number; shop names are escaped."""
    report = ps.parse(body("@everyone <img src=x> [link](http://evil)", f"cz {NEW_EAN} 111"), builtin())
    ps.check_lines(report, fetch=lambda s, i: ok("Evil @admin [x](http://y) <b>|"), sleep=lambda _: None)
    comment = ps.render_comment(report)
    assert "@everyone" not in comment and "<img" not in comment and "http://evil" not in comment
    assert "@admin" not in comment  # a zero-width space breaks the mention
    assert "\\[x\\]\\(http://y\\)" in comment and "\\<b\\>" in comment and "\\|" in comment


def test_check_lines_and_validity() -> None:
    report = ps.parse(body(f"cz {NEW_EAN} 111", f"cz {BUTTER} 1462148", f"cz {OTHER_EAN} 222"), builtin())
    calls: list[tuple[str, int]] = []
    sleeps: list[float] = []

    def fetch(shop: str, product_id: int) -> Any:
        calls.append((shop, product_id))
        return ok() if product_id == 111 else ps.Check(ps.NOT_FOUND)

    ps.check_lines(report, fetch=fetch, sleep=sleeps.append)
    assert calls == [("cz", 111), ("cz", 222)]  # "already there" is not looked up
    assert sleeps == [0.5]
    assert not report.valid  # 222 not found
    report.lines[2].check = ps.Check(ps.ARCHIVED)
    assert report.valid
    assert "<!-- products-sha256: " in ps.render_comment(report)
    assert ps.render_comment(report).startswith(ps.COMMENT_MARKER)


def test_digest_follows_the_lines_only() -> None:
    a = ps.parse(body(f"cz {NEW_EAN} 111"), builtin())
    b = ps.parse(body(f"cz  {NEW_EAN} 111".replace("  ", " ")) + "\nmore text", builtin())
    c = ps.parse(body(f"cz {NEW_EAN} 112"), builtin())
    assert a.digest == b.digest != c.digest


@pytest.mark.parametrize(
    ("response", "result"),
    [
        ({"id": 7, "name": "A", "slug": "a", "archived": False}, ps.Check(ps.OK, "A", "a")),
        ({"id": 7, "name": "A", "archived": True}, ps.Check(ps.ARCHIVED, "A", None)),
        ({"id": 8, "name": "A"}, ps.Check(ps.UNCHECKED)),
        (["not", "a", "dict"], ps.Check(ps.UNCHECKED)),
        (404, ps.Check(ps.NOT_FOUND)),
        (403, ps.Check(ps.BLOCKED)),
        (500, ps.Check(ps.UNCHECKED)),
        (urllib.error.URLError("down"), ps.Check(ps.UNCHECKED)),
    ],
)
def test_fetch_product(response: Any, result: Any) -> None:
    def urlopen(request: Any, timeout: float) -> Any:
        assert request.full_url == "https://www.rohlik.cz/api/v1/products/7"
        assert request.get_header("User-agent").startswith("RohlikBarcode-ProductCheck/")
        if isinstance(response, int):
            raise urllib.error.HTTPError(request.full_url, response, "x", {}, None)
        if isinstance(response, Exception):
            raise response
        return io.BytesIO(json.dumps(response).encode())

    with patch.object(ps.urllib.request, "urlopen", urlopen):
        assert ps.fetch_product("cz", 7) == result


def test_apply_follows_the_labels() -> None:
    data = ps.load_builtin()
    report = ps.parse(
        body(
            f"cz {NEW_EAN} 111",  # new, ok
            f"de {NEW_EAN} 222",  # new, archived
            f"cz {OTHER_EAN} 333",  # new, unchecked
            f"cz {BUTTER} 999",  # conflict, ok
            "cz 8594003963759 -",  # remove
        ),
        ps.builtin_ids(data),
    )
    results = {111: ok(), 222: ps.Check(ps.ARCHIVED), 333: ps.Check(ps.UNCHECKED), 999: ok()}
    ps.check_lines(report, fetch=lambda s, i: results[i], sleep=lambda _: None)

    applied, skipped = ps.apply(json.loads(json.dumps(data)), report, set())
    assert [line.product_id for line in applied] == [111, None]
    assert [line.product_id for line in skipped] == [222, 333, 999]

    changed = json.loads(json.dumps(data))
    applied, skipped = ps.apply(changed, report, {"include-archived", "trust-unchecked", "replace"})
    assert skipped == []
    ids = ps.builtin_ids(changed)
    assert ids[("cz", NEW_EAN)] == 111 and ids[("de", NEW_EAN)] == 222
    assert ids[("cz", OTHER_EAN)] == 333 and ids[("cz", BUTTER)] == 999
    assert ("cz", "8594003963759") not in ids
    assert "8594003963759" not in [row["ean"] for row in changed["products"]]
    assert ps.validate_builtin(changed) == []  # sorted as applied, not only once dumped


def test_dump_is_canonical() -> None:
    data = {"version": 2, "products": [{"ean": "b", "shops": {"de": 2, "cz": 1}}, {"ean": "a", "shops": {}}]}
    assert ps.dump_builtin(data) == '{\n  "version": 2,\n  "products": [\n    {"ean": "b", "shops": {"cz": 1, "de": 2}}\n  ]\n}\n'


def test_apply_command_refuses_a_changed_issue(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """An issue edited after its check (different hash) is not applied."""
    checked = ps.parse(body(f"cz {NEW_EAN} 111"), builtin())
    comment = tmp_path / "checked.md"
    comment.write_text(ps.render_comment(checked))
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"issue": {"number": 5, "labels": [{"name": "accepted"}], "body": body(f"cz {NEW_EAN} 112")}}))
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    written: list[str] = []
    monkeypatch.setattr(ps.Path, "write_text", lambda self, text, encoding=None: written.append(str(self)))
    monkeypatch.setattr(ps, "check_lines", lambda report: pytest.fail("must not look anything up"))
    status = ps.main(
        ["apply", "--checked-comment", str(comment), "--pr-body", str(tmp_path / "pr.md"), "--message", str(tmp_path / "m.md")]
    )
    assert status == 3
    assert written == [str(tmp_path / "m.md")]  # products.json untouched


def test_heading_inside_the_field_is_an_error() -> None:
    """A `### ` line inside the field's code block doesn't end the field."""
    report = ps.parse(body(f"cz {BUTTER} 1462148", "### oops", f"cz {NEW_EAN} 5"), builtin())
    assert [line.number for line in report.lines] == [1, 3]
    assert report.errors == ["Line 2 is not `<shop> <barcode> <product id>` or `<shop> <barcode> -`."]


def _recheck(tmp_path: Any, monkeypatch: pytest.MonkeyPatch, results: dict[int, Any]) -> tuple[int, str]:
    monkeypatch.setattr(ps, "fetch_product", lambda shop, product_id: results.get(product_id, ok()))
    monkeypatch.setattr(ps.time, "sleep", lambda _: None)
    out = tmp_path / "out"
    out.write_text("")
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    status = ps.main(["recheck", "--report", str(tmp_path / "report.md")])
    return status, out.read_text()


def test_recheck_counts_what_it_could_not_check(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """The issue is closed only when everything was checked; mostly blocked fails."""
    ids = sorted(ps.builtin_ids(ps.load_builtin()).values())
    assert _recheck(tmp_path, monkeypatch, {}) == (0, "problems=0\nunchecked=0\n")
    status, out = _recheck(tmp_path, monkeypatch, {ids[0]: ps.Check(ps.NOT_FOUND), ids[1]: ps.Check(ps.BLOCKED)})
    assert (status, out) == (0, "problems=1\nunchecked=1\n")
    assert "1 more couldn't be checked" in (tmp_path / "report.md").read_text()
    status, out = _recheck(tmp_path, monkeypatch, {i: ps.Check(ps.BLOCKED) for i in ids})
    assert status == 1 and f"unchecked={len(ids)}" in out


def _apply_now(tmp_path: Any, monkeypatch: pytest.MonkeyPatch, checked_at: str) -> int:
    report = ps.parse(body(f"cz {NEW_EAN} 111"), builtin())
    comment = tmp_path / "checked.md"
    comment.write_text(ps.render_comment(report))
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"issue": {"number": 5, "labels": [{"name": "accepted"}], "body": body(f"cz {NEW_EAN} 111")}}))
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    monkeypatch.setattr(ps, "_now", lambda: ps.datetime(2026, 12, 4, 12, 0, tzinfo=ps.timezone.utc))
    monkeypatch.setattr(ps, "check_lines", lambda report: [setattr(line, "check", ok()) for line in report.lines])
    written: list[str] = []
    monkeypatch.setattr(ps.Path, "write_text", lambda self, text, encoding=None: written.append(str(self)))
    return ps.main([
        "apply", "--checked-comment", str(comment), "--pr-body", str(tmp_path / "pr.md"),
        "--message", str(tmp_path / "m.md"), "--checked-at", checked_at,
    ])


def test_apply_waits_for_the_check_to_settle(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """A check that changed moments ago may not be what the maintainer read."""
    assert _apply_now(tmp_path, monkeypatch, "2026-12-04T11:59:00Z") == 3
    assert _apply_now(tmp_path, monkeypatch, "2026-12-04T11:57:00Z") == 0


def test_apply_reads_the_issue_from_a_file(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """--event: the issue the workflow fetched, used instead of the triggering event."""
    checked = ps.parse(body(f"cz {NEW_EAN} 111"), builtin())
    comment = tmp_path / "checked.md"
    comment.write_text(ps.render_comment(checked))
    issue = tmp_path / "issue.json"
    issue.write_text(json.dumps({"issue": {"number": 5, "labels": [], "body": body(f"cz {NEW_EAN} 112")}}))
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(tmp_path / "missing.json"))
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    monkeypatch.setattr(ps.Path, "write_text", lambda self, text, encoding=None: None)
    status = ps.main([
        "apply", "--checked-comment", str(comment), "--pr-body", str(tmp_path / "pr.md"),
        "--message", str(tmp_path / "m.md"), "--event", str(issue),
    ])
    assert status == 3  # read from the file: its lines differ from the checked ones
