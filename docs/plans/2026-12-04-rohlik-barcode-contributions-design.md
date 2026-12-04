# Rohlík Barcode: sharing taught products with everyone

Date: 2026-12-04. Status: built (0.2.0), after one plan review. Extends `2026-12-04-rohlik-barcode-integration-design.md` (§4.2, §9).

## 1. Goal

What one household teaches should reach every user, with as little effort as pressing a button, and without letting a wrong or malicious entry put the wrong product into everyone's cart.

Non-goals:
- Sending anything automatically.
- Downloading the built-in list between releases. That could come later, separately.
- Matching names.

## 2. Decisions

1. **Only barcodes and product IDs are shared and stored. Names are not.** Names change, and an EAN plus a product ID is all a mapping needs. Names are fetched for display only (§5, §6.3) and never decide anything.
2. **The only automatic check is that the product ID exists in that shop.**
3. **The user sends; a maintainer accepts.** The integration only prepares a pre-filled GitHub issue, which the user can edit and submits with their own account. Nothing reaches the built-in list without a maintainer's decision.

## 3. Verified facts

Checked on 2026-12-04 with anonymous GETs.

1. **`GET https://<shop domain>/api/v1/products/<id>`:**
   - Returns 200 with JSON (`id`, `name`, `archived`, …) for an existing product.
   - Returns 404 for an unknown ID, and 400 for a non-numeric one.
   - IDs are per shop: Rohlík.cz's 1462148 is 404 on knuspr.de and gurkerl.at.
2. **Cloudflare blocks the default `Python-urllib` User-Agent** (403, error 1010). A User-Agent naming the project, Home Assistant's aiohttp one, and python-requests all get 200. Every request must set a User-Agent.
3. **Shop domains** come from rohlik-api's shop list: cz `www.rohlik.cz`, de `www.knuspr.de`, at `www.gurkerl.at`, hu `www.kifli.hu`, ro `www.sezamo.ro`.
4. **Pre-filled issue forms:** `https://github.com/<owner>/<repo>/issues/new?template=<file>&<field id>=<value>` fills a form field by its `id`. This is per GitHub's documentation and not tested yet.
   - Newlines are encoded as `%0A`. Checkboxes are left for the user to tick.
   - Keep links under about 4,000 characters: a sign-in redirect re-encodes the URL, which grows it. 100 lines is about 3,500.
   - GitHub's mobile app may drop the pre-fill, so the notification says to open the link in a browser.
5. **From GitHub's documentation, not tested here:**
   - Pull requests opened with `GITHUB_TOKEN` trigger no workflows.
   - Workflows can only open pull requests if the repository setting "Allow GitHub Actions to create and approve pull requests" is on.
   - Labels added with `GITHUB_TOKEN` don't trigger `labeled` workflows.
   - On a personal repository, only collaborators can add labels.

## 4. Data format and migration

**Built-in list:** `custom_components/rohlik_barcode/data/products.json` drops names:

```json
{"version": 2, "products": [{"ean": "8595643813046", "shops": {"cz": 1462148}}]}
```

- One row per EAN, sorted by EAN, with an integer product ID per shop.
- The 15 existing rows are converted.
- `load_builtin` accepts only version 2. The file ships with the integration.

**Household data** in `.storage/rohlik_barcode` moves to Store version 2:

- **Mappings:** `{"id": 1462148, "source": "teaching", "created": "…", "shared": null}`.
- **Names:** a new top-level `names` key: `{"cz": {"1462148": {"name": "…", "fetched": "…"}}}`.
- **The Store class** is a subclass with `_async_migrate_func`, because a plain `Store` raises on a version mismatch. Migration 1 → 2:
  - moves non-empty mapping names into `names` (`async_link` stored `""`);
  - drops `name` from mappings;
  - sets `shared: null`;
  - keeps pending scans as they are. Their candidates keep names on purpose: they are a short-lived list shown on the phone.
- **`async_load`** adds `names` to the keys it rebuilds; otherwise it would be dropped silently.
- **`link()`** writes `shared: null`, so a re-linked barcode can be shared again.
- **Release as 0.2.0.** The release notes say a downgrade to 0.1.x can't read the data.
- **Tests that change:**
  - `test_barcode.py` asserts names;
  - the v1 storage fixtures in `test_regressions.py` and `test_regressions_2.py` become migration tests;
  - `Product.name` uses move to the name cache.

## 5. Names in the integration

Names are used for the result event's `product_name`, the outcome notification, the Pending products sensor and the share notification (§6.1).

**Sources:**
- search candidates at teaching time (no request);
- otherwise the public product endpoint (§3.1), requested by the integration:
  - its **own aiohttp session with a `DummyCookieJar`**, so no cookies link the requests;
  - a User-Agent naming the project;
  - a 3 s timeout;
  - only the product ID is sent.

HA-RohlikCZ uses its own session, so no account cookie is involved.

**Timing:**
- **A known product with no cached name:** the fetch starts **together with** `add_to_cart`, which itself waits for HA-RohlikCZ's account refresh. Once the add returns, the scan waits at most 1 s more for the name, still inside the scan lock so results keep their order.
  - The add is never delayed.
  - Following scans wait at most that 1 s, and only on a cache miss.
- **Cached name older than 30 days:** refreshed with `entry.async_create_background_task` after the scan.
- **Failures:**
  - not cached in the Store;
  - an in-memory back-off of 10 minutes per product;
  - after 5 failures in a row, a breaker stops all name requests for 1 hour.
- **`product_name`:** the cached name, even when stale. `None` if there is none; the outcome notification already falls back to `#<id>`.

The README states that the integration sends product IDs to Rohlík from the household's IP address, without an account, to show names.

## 6. Sharing

### 6.1 In the integration

**A Share taught products button,** and the action `rohlik_barcode.share`.

- **Action fields:** `include_conflicts`, `include_shared`, `exclude` (list of barcodes).
- **Action response:** `url`, `count`, `remaining`, `products` (shop, EAN, ID, cached name).

**Selected:**
- household mappings, in every shop, whose (shop, EAN) is **missing** from the built-in list;
- not shared in the last 60 days.

**Never selected:**
- blocked barcodes;
- **conflicts** (the built-in list has a different ID), unless `include_conflicts`. A household mapping is often a deliberate substitute, not a claim about the product's identity.

**Batches:**
- At most 100 lines per link. `remaining` says how many are left.
- Each press gives the next batch, in a notification of its own, so an unsent link is never replaced. `include_shared` offers shared ones again.

**The link:** the pre-filled issue (§6.2), with lines `<shop> <ean> <id>`. Nothing else from the household goes in it: no names, dates, account or Home Assistant data.

**The persistent notification:**
- lists each product with its cached name, so the user sees what they are about to publish;
- says the issue is public under their GitHub account;
- says lines can be deleted in the issue before sending;
- says to open the link in a browser.

**Marking shared:** pressing the button marks the batch `shared` with the time. Whether the issue was sent can't be known. Rows still missing from the built-in list are offered again after 60 days.

**Nothing to share:** a notification says so, and the action returns `count: 0`.

### 6.2 Issue form

`.github/ISSUE_TEMPLATE/add-products.yml`. The `products` label must exist in the repository, or the form applies no label.

- **`products`** (textarea, `render: text`, required). One line each:
  - `<shop> <ean> <id>` to add;
  - `<shop> <ean> -` to remove a wrong row.
- **A required checkbox:** "Each barcode is exactly this product (same size and variant), not a substitute."
- **A required checkbox:** "I understand this issue is public."

The form can also be filled in by hand, with the ID from the shop's product URL. That's the way to report a wrong built-in row.

### 6.3 Checking workflow

`.github/workflows/products-check.yml`:
- on `issues: [opened, edited]`, only for issues labelled `products`;
- `permissions: issues: write, contents: read`;
- `concurrency: products-${{ github.event.issue.number }}` with cancel-in-progress.

**Steps:**
1. **Read the issue body from the event file,** never from an expression inside `run:`.
2. **Remove labels:** on every edit, `accepted` and `products-valid` are removed first.
3. **Parse the `products` field.**
   - Each line must match `^(cz|de|at|hu|ro) (\d{8,14}) (\d{1,10}|-)$`.
   - More than 100 lines rejects the whole issue before any request.
   - A duplicate (shop, EAN) within the issue is rejected.
4. **Per line:**
   - **The EAN** normalises with the integration's rules. `barcode.py` is loaded **by file path** (`importlib.util.spec_from_file_location`), because importing the package would import Home Assistant.
   - **Against `products.json` on the default branch:**
     - add: **new**, **already there** (same ID), or **conflict** (different ID);
     - remove: **remove** (the row exists) or **nothing to remove**.
   - **The ID:** `GET /api/v1/products/<id>` on the shop's domain, with the project's User-Agent, at most 2 requests a second. Results:
     - 200 → `ok`, or `archived` if `archived` is true, with the current Rohlík name, shown and not stored;
     - 404 → `not found`;
     - 403 → `blocked`;
     - anything else → `unchecked`.

     Removals are not looked up.
5. **One bot comment,** replaced on each run:
   - a table of line number, shop, EAN, ID, result, current name, and a link to the product page;
   - only validated tokens are echoed, and bad lines by number only, so no markdown or mentions are injected;
   - a **SHA-256 of the normalised lines.**
6. **Label** `products-valid` if every line is new/already there/remove, and ok or archived; otherwise `products-invalid`.

**The script:** stdlib Python in `scripts/products.py`, run by `actions/setup-python` with no dependencies installed.

### 6.4 Accepting

`.github/workflows/products-accept.yml`, on `issues: [labeled]`:

- **The job runs only if `github.event.label.name == 'accepted'`.** Only collaborators can add it.
- **Modifier labels must be added before `accepted`:**
  - `replace`: conflict lines take the issue's ID;
  - `include-archived`: archived lines are added;
  - `trust-unchecked`: blocked or unchecked lines are added, after checking by hand.
- **`permissions: contents: write, issues: write`.** Actions pinned by commit SHA. No dependencies installed and no tests run in this job.

**Steps:**
1. Re-parse and re-check, and compare the hash with the latest bot comment's. **If they differ, stop and comment:** the issue changed after the check.
2. Apply the accepted lines to `products.json`:
   - new and ok rows;
   - modifier-allowed rows;
   - removals, which delete that shop's ID and the row when no shop is left.

   Keep the file sorted.
3. **Push the branch `products/issue-<n>`,** and comment a link to `compare/main...products/issue-<n>?expand=1`. The maintainer opens the pull request.
   - All CI runs on it as on any pull request: tests, hassfest, Marketplace validation.
   - No repository setting is needed.

The pull request body template repeats the table with product links, so the reviewer sees names next to the numbers.

**Merging** and "Closes #n" close the issue. The next release ships the rows.

### 6.5 Keeping the list right

- **Spam issues** cost only a comment each. Nothing reaches `main` without a maintainer opening and merging a pull request.
- **A wrong but existing ID** passes the automatic check. The protections are the exactness checkbox, conflicts being excluded by default, and the maintainer seeing each current name in the comment and pull request.
- **Bad rows:**
  - a household overrides one at once with `link` or `block`;
  - anyone can request removal or correction with the same form (`-` or a conflict line);
  - an unlinked household mapping falls back to the built-in row, which is why removal exists.
- **Weekly check:** `.github/workflows/products-recheck.yml` checks every built-in ID (rate-limited, read-only) and opens or updates one issue listing rows that are now 404 or archived.

## 7. Documentation

- README, "Contributing products":
  - the button;
  - what is shared and that it's public;
  - the form, including removals;
  - review and labels;
  - the direct name requests to Rohlík.
- `CONTRIBUTING` notes for maintainers: the labels, their order, and creating the `products` label.
- The integration design's §9 points here.
- The 0.2.0 release notes cover the format change and that a downgrade can't read the data.

## 8. Testing

- **`scripts/products.py`** unit tests (mocked HTTP):
  - parsing (regex, 100-line cap, duplicates, removals);
  - normalisation via the file-path import;
  - the new/already there/conflict/remove cases;
  - 200, archived, 404, 403 and errors;
  - hash stability;
  - echo safety (markdown and mentions in a bad line are not echoed).
- **Integration tests:**
  - share selection: missing only, conflicts opt-in, blocked excluded, 60-day re-offer, next batch on each press, `exclude`, 100-line cap;
  - link encoding;
  - name cache: from candidates, fetched alongside the add, the 1 s wait, stale names on failure, back-off and breaker, background refresh;
  - Store migration v1 → v2: names moved, empty names skipped, `shared` set;
  - `link()` resetting `shared`.
- **The first real issue** is a manual end-to-end test. It also shows whether Rohlík answers GitHub's runners.

## 9. Resolved questions

1. **`shared` marker:** a timestamp; rows still missing are re-offered after 60 days.
2. **Archived products:** accepted only with `include-archived`.
3. **Name fetch:** acceptable as revised in §5. It runs alongside the add, with at most 1 s of extra wait.
4. **Format:** lines with a strict regex, not JSON.
