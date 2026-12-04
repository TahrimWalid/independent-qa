# Test design techniques

Contents:
1. Equivalence partitions and boundary values
2. Decision tables
3. State transitions
4. Pairwise combinations (`scripts/pairwise.py`)
5. Roles × actions (authorization matrix)
6. Error guessing
7. Choosing a technique

Random poking finds random bugs. These techniques pick a small set of tests that covers a lot, and give each test a reason. Use them in Phase 2 and 3, choosing by risk (`test-strategy.md` §3). Record one `coverage.csv` row per partition, rule, transition or matrix cell group, not one per typed value.

## 1. Equivalence partitions and boundary values

Split each input into **partitions**: groups of values the product should treat the same way, valid and invalid. Test one value from each partition, then the **boundaries**, where off-by-one bugs live: just below, on, and just above each edge.

Example: "quantity, 1–99".

| Partition | Values to try |
|---|---|
| Below the range | 0, −1 |
| In range | 1, 2, 50, 98, 99 |
| Above the range | 100 |
| Not a whole number | 1.5, `abc`, empty |

Look for boundaries nobody wrote down, too: a database column length (255), 2^31−1, a page size (20 items on page one, so try 20 and 21), file size limits, the end of a month or year, midnight. `edge-cases.md` has ready-made values for each data type.

## 2. Decision tables

Use these for business rules that combine several conditions: discounts, shipping, permissions, feature flags, eligibility. Write the conditions as rows and each combination as a column, then add the expected outcome. Merge columns where a condition makes no difference (`–`). Each remaining column is one test.

| Member? | yes | yes | no | no |
|---|---|---|---|---|
| Coupon? | yes | no | yes | no |
| **Expected discount** | 15% (coupon only, they don't stack) | 10% | 15% | none |

Columns the requirements don't settle are questions for the team. They're often where the bugs are.

## 3. State transitions

Use this for anything with a lifecycle: an order (draft → submitted → paid → shipped, or cancelled, or refunded), an account (invited → active → locked → deleted), a subscription, a document with an approval flow. Write the table of states × events in `inventory.md`:

| State \ Event | submit | pay | cancel | ship |
|---|---|---|---|---|
| draft | submitted | not allowed | deleted | not allowed |
| submitted | not allowed | paid | cancelled | not allowed |
| paid | not allowed | **not allowed (no second charge)** | refunded | shipped |
| shipped | not allowed | not allowed | not allowed (return instead) | not allowed |

Then:
- Test every allowed transition at least once.
- Test every disallowed transition the UI or API makes reachable: back button after submitting, a second tab still showing the old state, a link in an old email, the same request sent twice.

Disallowed transitions that succeed are often serious: a double charge, a shipped order cancelled, a deleted account that still logs in.

## 4. Pairwise combinations (`scripts/pairwise.py`)

Most bugs caused by the environment or by settings need one factor, or two factors together, to show up. Covering every **pair** of values finds them with far fewer runs than covering every combination:

```bash
python3 <skill_dir>/scripts/pairwise.py --factor browser=chromium,firefox,webkit \
  --factor viewport=1440x900,390x844 --factor role=logged_out,user,admin \
  --factor locale=en-US,de-DE,ar --exclude role=logged_out,locale=ar --format md
```

This gives 10 rows instead of 54 combinations, and prints a summary to stderr. Paste the table into `test-plan.md` under the environment matrix. You can also keep the factors in a YAML file (`factors:` and an optional `exclude:` list) and pass its path. `--exclude` removes combinations that can't happen together. The output is the same every time for the same input, so a re-test runs the same matrix.

Use it for:
- browsers × viewports × roles × locales
- devices × OS versions × orientation
- terminal sizes × `TERM` × `NO_COLOR` × locale
- combinations of settings and feature flags

Don't use it for rules where three or more conditions interact, such as money calculations with several modifiers. Use a decision table there, or every combination.

## 5. Roles × actions (authorization matrix)

When the app has more than one role, or keeps several users' or tenants' data apart, write the expected access for each role and action:

| Role \ Action | List orders | View an order | Edit | Delete | Export | Admin page |
|---|---|---|---|---|---|---|
| logged out | → login | → login | → login | → login | → login | → login |
| user A (own order) | own only | allow | allow | allow | own only | deny |
| user B (A's order) | A's not listed | deny (403/404) | deny | deny | A's not included | deny |
| admin (if allowed) | all | allow | allow | per policy | all | allow |

Check each cell through the UI and the same app routes the UI uses, only with accounts this run created (`security.md` §3; `api.md` §4 for APIs). After any "deny", check as the owner that nothing changed. Each row group becomes `coverage.csv` rows with area `security`, linked to the authorization risk. A cell that allows what it should deny is a finding: describe it, rate it, and stop probing it (`safety.md` §1).

## 6. Error guessing

Experienced testers know where bugs tend to be. Check the usual suspects in every area you test:

- Off-by-one at page edges, list ends, date ranges and limits
- Rounding and floating point in money (0.1 + 0.2), and currency conversion
- Time zones, daylight saving and "today" around midnight
- Stale data after an update: caches, counts, back-button pages, a second tab
- Validation done only in the browser, so the server accepts what the form refuses
- Double submit creating duplicates, and retries that aren't idempotent
- Empty, missing and null values: an empty name, a deleted parent record, an optional field left out
- Case and whitespace: `Bob@Example.com` versus `bob@example.com`, trailing spaces in a search
- Error paths that lose the user's input, or show a raw error
- Text shown unescaped, or escaped twice (`&amp;amp;`)
- Locale parsing: `1.000,50`, right-to-left text, long translations that overflow

Also start from this project's own history: bug classes in earlier runs (`.qa/runs/*/findings.jsonl`) and escapes (`.qa/escaped.jsonl`) show where its weak spots are.

## 7. Choosing a technique

| What you're testing | Start with |
|---|---|
| An input with ranges, lengths or formats | Partitions and boundaries (§1) |
| A rule that combines conditions | Decision table (§2) |
| Something with a lifecycle or workflow | State transitions (§3) |
| Many environments or settings | Pairwise (§4) |
| Several roles, users or tenants | Roles × actions (§5) |
| Any area, after the above | Error guessing (§6), then an exploratory session (`exploratory.md`) |
