# Rohlík Barcode: sharing taught products with everyone

Date: 2026-12-04. Status: plan, before review. Extends `2026-12-04-rohlik-barcode-integration-design.md` (§4.2, §9).

## 1. Goal

What one household teaches should reach every user, with as little effort as pressing a button, and without letting a wrong or malicious entry put the wrong product into everyone's cart.

Non-goals:
- Sending anything automatically.
- Downloading the built-in list between releases. That could come later, separately.
- Matching names.

## 2. Decisions

1. **Only barcodes and product IDs are shared and stored. Names are not.** Names change, and an EAN plus a product ID is all a mapping needs. Display names come from a cache, filled from Rohlík (§5).
2. **The only automatic check is that the product ID exists in that shop.** Name matching (e.g. against Open Food Facts) is not reliable enough to accept or reject on.
3. **The user sends; a maintainer accepts.** The integration only prepares a pre-filled GitHub issue. The user reviews it and submits it with their own account. Nothing reaches the built-in list without a maintainer's decision.

## 3. Verified facts

1. **A product ID can be checked without logging in.** `GET https://<shop domain>/api/v1/products/<id>` returns 200 with JSON (`id`, `name`, `archived`, …) for an existing product, and 404 for an unknown ID. Checked on 2026-12-04 for `www.rohlik.cz` (1462148: 200; 999999999: 404) and `www.knuspr.de` (13534: 200).
   - The bulk endpoint `/api/v1/products/card?products=<id>&products=<id>…` returns only the cards that exist (`[]` for none). It has no `archived` flag.
2. **Shop domains** come from rohlik-api's shop list: cz `www.rohlik.cz`, de `www.knuspr.de`, at `www.gurkerl.at`, hu `www.kifli.hu`, ro `www.sezamo.ro`.
3. **A pre-filled issue link works:** `https://github.com/<owner>/<repo>/issues/new?template=<file>&<field id>=<value>` fills issue-form fields.
   - The length limit is not verified: about 8,000 characters is commonly cited. The 100-line cap keeps a link near 3,500 characters, about the size of the release link generated for v0.1.0.
   - One product line, `cz 8595643813046 1462148`, is about 30 characters encoded.
4. **Per GitHub's documentation (not tested here), pull requests opened by a workflow using `GITHUB_TOKEN` don't trigger other workflows,** so the Tests workflow won't run on them by itself. A workflow can also only open pull requests if the repository setting "Allow GitHub Actions to create and approve pull requests" is on.
5. **Not verified:** whether Rohlík answers requests from GitHub's runners, which may be blocked as datacenter traffic. §6.4 covers the case where it doesn't.

## 4. Data format

`custom_components/rohlik_barcode/data/products.json` drops names:

```json
{"version": 2, "products": [{"ean": "8595643813046", "shops": {"cz": 1462148}}]}
```

- One row per EAN, sorted by EAN, with an integer product ID per shop.
- The 15 existing rows are converted, and their names dropped.
- `load_builtin` accepts only version 2. The file ships with the integration, so there is no old format to read.
- **Household mappings** in `.storage/rohlik_barcode` also stop storing names: `{"id": 1462148, "source": "teaching", "created": "…", "shared": null}`.
  - Store version 2.
  - Migration: stored names seed the name cache (§5), then are removed.
  - `shared` is new (§6.1).

## 5. Names in the integration

Names are needed for:
- the result event's `product_name` (used in TTS and notifications);
- the outcome notification;
- the Pending products sensor.

A **name cache** keyed by (shop, product ID) is stored in the same Store, entries `{"name": "…", "fetched": "…"}`.

**Filled from:**
- search candidates at teaching time (no extra request);
- otherwise, the public product endpoint (§3.1), asked by the integration directly with Home Assistant's shared HTTP client:
  - anonymous, a 3 s timeout;
  - the domain from the shop code (§3.2);
  - a User-Agent naming the project.

**When:**
- **Known product, name not cached:** the name is fetched **after** the add, and the result fires when it arrives or the timeout ends (`product_name` is `None` then). The add is never delayed by it.
- **Cached name older than 30 days:** refreshed in the background after the scan. The scan uses the old name.
- **Fetch fails:** the result is not affected. A failure is not cached, and the next scan tries again.

This is the integration's first direct request to Rohlík. It sends only a product ID, with no account data.

## 6. Sharing

### 6.1 In the integration

- **A Share taught products button** (button entity), and the action `rohlik_barcode.share` (response: `url`, `count`, `remaining`).
- **Selected:** household mappings, in every shop, that are not shared yet (`shared` is `null`) and whose (shop, EAN) is missing from the built-in list or has a different ID there.
  - Blocked barcodes are never shared.
  - The action's `include_shared: true` also takes mappings shared before.
- **The link:** the pre-filled issue (§6.2), with lines `<shop> <ean> <id>`.
  - At most 100 lines per link. `remaining` says how many are left for another press.
  - Nothing else from the household is in it: no names, dates, account or Home Assistant data.
- **Pressing the button:**
  - creates a persistent notification: "N products are ready to share. The link opens a public GitHub issue with their barcodes and product numbers, which you can check before sending. Anyone can see what you share."
  - marks those mappings `shared` with the current time. There is no way to know whether the issue was actually sent; `include_shared` covers resending.
- **Nothing to share:** the button creates a notification saying so, and the action returns `count: 0`.

### 6.2 Issue form

`.github/ISSUE_TEMPLATE/add-products.yml`, label `products`:

- **`products`** (textarea, required): one `<shop> <ean> <id>` per line.
- **A required checkbox:** "Each barcode is exactly this product (same size and variant), not a similar one."
- **A required checkbox:** "I understand this issue is public."

The form can also be filled in by hand, with the product ID taken from the shop's product URL.

### 6.3 Checking workflow

`.github/workflows/products.yml`, on `issues: [opened, edited]` for issues labelled `products`:

1. Parse the `products` field. The script reads the issue body from the event file, never from an expression inside `run:`.
2. Per line:
   - Format: shop is one of cz/de/at/hu/ro; EAN normalises with the integration's own rules (check digit, restricted prefixes); ID is a positive integer.
   - Against `products.json` on the default branch:
     - **new:** the (shop, EAN) isn't there;
     - **already there:** same ID;
     - **conflict:** a different ID.
   - **ID exists:** `GET /api/v1/products/<id>` on the shop's domain, at most 2 requests a second. Results:
     - 200 → `ok`, or `archived` if `archived` is true;
     - 404 → `not found`;
     - anything else → `unchecked`.
3. **One bot comment,** updated on each edit, with a table: line, result, and a link to the product page. Labels:
   - `products-valid` if every line is new or already there, and ok or archived;
   - `products-invalid` otherwise.
4. **Script:** stdlib Python in `scripts/products.py`. It reuses `barcode.py` by import, so the rules can't drift.

Permissions: `issues: write`, `contents: read`.

### 6.4 Accepting

**The maintainer adds the label `accepted`.** Only people with triage rights can add labels. This triggers `issues: [labeled]`:

1. Re-run the check.
2. Write the new rows into `products.json`:
   - lines that are **new** and **ok**;
   - **archived** lines only if the maintainer also added `include-archived`;
   - **conflict** lines only if the maintainer also added `replace`, which takes the issue's ID.
3. Run the repository's tests in the same job (§3.4: they won't run on the pull request by themselves).
4. Open a pull request "Add N products from #<issue>" with "Closes #<issue>".

`unchecked` lines are added only with the label `trust-unchecked`. That's for the case where Rohlík blocks GitHub's runners and the maintainer checked by hand.

Permissions: `contents: write`, `pull-requests: write`, `issues: write`. The repository setting from §3.4 must be on.

**The maintainer merges the pull request,** and the next release ships the rows. Merging closes the issue.

### 6.5 Abuse and mistakes

- **Spam issues** cost only a comment each. Nothing reaches `main` without a maintainer.
- **A wrong but existing product ID** passes the automatic check. The protections are the exactness checkbox and the maintainer's review: the comment links each product page, so the maintainer can open a few.
- **A wrong row in a release:** a household fixes it for itself with `link` or `block` (household data wins over the built-in list), and a correction issue with the right ID shows as a conflict.

## 7. Documentation

- README, "Contributing products": the button, what is shared and that it is public, the form for manual entries, and how review works.
- The design doc's §9 points here.

## 8. Testing

- Unit tests for `scripts/products.py`: parsing, normalisation, the new/already-there/conflict cases, the HTTP results (mocked), and that the issue body is never evaluated.
- Integration tests for:
  - share selection (unshared, differing, blocked excluded, the 100-line cap, marking `shared`);
  - the link format;
  - the name cache (filled from candidates; fetched after the add; the timeout; the 30-day refresh; failures not cached);
  - Store migration v1 → v2.

## 9. Open questions for review

1. Is marking `shared` when the link is created (without knowing whether the issue was sent) right, or should every press offer everything not yet built in?
2. Should `archived` products be accepted at all? A product can come back to stock under the same ID.
3. Are the 3 s name fetch after the add, and a result fired without a name on timeout, acceptable for TTS feedback?
4. Is one `<shop> <ean> <id>` textarea robust enough, or should the issue carry a JSON block?
