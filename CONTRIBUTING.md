# Contributing

## Adding products to the built-in list

Products come in as issues made with the **Add products** form, usually pre-filled by the integration's **Share taught products** button, or created by the integration itself with the household's GitHub token (same text as the form; the check adds the `products` label when GitHub dropped it). Three workflows handle them; `scripts/products.py` does the work.

Installations download `products.json` from the default branch daily, so what is merged there reaches them within a day, without a release.

### Labels

Create these labels once (the form's label must exist, or new issues get no label):

```sh
for label in products products-valid products-invalid accepted replace include-archived trust-unchecked products-recheck; do
  gh label create "$label" --repo dvejsada/ha-barcode-scanner --force
done
```

| Label | Set by | Meaning |
|---|---|---|
| `products` | the form | An "Add products" issue: the check runs on it. |
| `products-valid` / `products-invalid` | the check | Whether every line can be accepted as it is. |
| `accepted` | a maintainer | Write the accepted lines to a branch. |
| `replace` | a maintainer, before `accepted` | Lines that conflict with the built-in list take the issue's product ID. |
| `include-archived` | a maintainer, before `accepted` | Products the shop no longer sells are added too. |
| `trust-unchecked` | a maintainer, before `accepted` | Lines the shop couldn't confirm (it blocked the request, or failed) are added: check them by hand first. |
| `products-recheck` | the weekly recheck | The issue listing built-in products that are gone or no longer sold. |

### Reviewing an issue

1. **Products check** (on every new or edited issue) comments a table: each line, whether it is new, already there, a conflict or a removal, whether the product exists, and its current name and page on the shop. It removes `accepted` whenever the issue changes.
2. Open a few product pages and compare them with the barcodes. Names are shown for review only: they are never stored, and differences in wording don't matter. Barcode substitutes do: the same barcode must be exactly this product.
3. Add any modifier labels, then `accepted` (adding them together works too).
4. **Products accept** checks that the issue is still exactly what was checked (by a hash in the bot's comment), and refuses if the check changed in the last 2 minutes, since you may have read the one before. Then it writes the lines into `products.json` on the branch `products/issue-<n>`, and comments a link to open the pull request with a prepared description. Open it: the tests and validations run on it as on any pull request. Its diff is the real review of what gets in. Merging it closes the issue.

The accept job can write to the repository, so it runs only git and the standard-library script, with no third-party actions or dependencies.

### Issues from people with write access

When the check passes on an issue whose author can write to the repository (admin, maintain or write permission), **Products check** starts **Products accept** right away, with no review and no waiting: such a person could change the list directly anyway. It commits the lines straight to the default branch, starts **Tests** on that commit (a push with the workflow token starts no workflows by itself), comments, and closes the issue. A check that fails, or lines that need a modifier label (conflicts, archived or unconfirmed products), still wait for a maintainer as above.

To review your own issues too, don't make them from an account with write access.

### Weekly recheck

**Products recheck** checks every built-in product ID against its shop on Mondays, and keeps one issue labelled `products-recheck` listing those that are gone or no longer sold. The issue is closed only when every product could be checked, and the run fails, changing nothing, when the shop blocked most requests. Fix them with the form (`<shop> <barcode> -` to remove, or a new ID with `replace`).
