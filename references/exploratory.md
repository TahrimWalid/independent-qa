# Exploratory testing sessions

Contents:
1. Why and when
2. Charters
3. Tours
4. Product coverage outline (SFDIPOT)
5. Session notes and debrief

## 1. Why and when

The coverage matrix checks what someone already thought of. Exploratory testing finds what nobody thought of: you learn, design and run tests at the same time, and let each result decide the next test. To keep it accountable, this skill uses session-based test management (Jonathan and James Bach, 2000). Each session:

- has one **charter**, so it has a mission and can't drift into aimless clicking
- is **time-boxed**: 45–60 minutes at `standard` and `exhaustive`, 20–30 minutes at `quick`
- keeps **notes** as it goes
- ends with a short **debrief** that says what was covered and what wasn't

How many sessions to run:
- `quick`: one on the core journey, if time allows
- `standard`: at least one for each high risk in `risks.csv`
- `exhaustive`: one for each high and medium risk, plus any area where findings cluster

Sessions belong to Phase 2, after the coverage matrix for that area, when you know the area well enough to probe it. They follow every rule in `safety.md`: the same accounts, data and side-effect limits. Exploring means curiosity, not attacking: no payloads, scanners or brute force. If `limits.parallel_agents` allows it and the environment isn't production, sessions can run as parallel subagents. Give each one its charter, the linked risks, the accounts by role and the safety rules, and nothing about other sessions' results, so they don't anchor on each other.

## 2. Charters

Elisabeth Hendrickson's template (*Explore It!*): **Explore** \<target> **with** \<resources> **to discover** \<information>.

- Explore checkout **with** Stripe test cards (declined, needs 3-D Secure, insufficient funds) **to discover** whether a failed payment can always be recovered without paying twice.
- Explore the invoice list **with** 0, 1, 20, 21 and 500 invoices **to discover** problems with pagination, sorting and totals.
- Explore the settings screen at 40x12 and 80x24 **with** the keyboard only **to discover** controls that can't be reached.
- Explore the `/bookings` API **with** two fresh accounts' tokens **to discover** gaps in object-level authorization.

Good sources of charters:
- high risks in `risks.csv`
- dead ends from the persona pass
- areas where findings cluster: where there is one bug there are usually more, so explore around each confirmed one
- changed areas in diff mode
- surprises from the coverage pass

## 3. Tours

James Whittaker's tours (*Exploratory Software Testing*, 2009) give a session a style. Pick the ones that suit the charter.

| Tour | What to do |
|---|---|
| **Money** | Use every feature the landing page, app-store text or README promises. Does each one work as sold? |
| **Landmark** | Hop between the key features in different orders. |
| **Intellectual** | Ask the product to do the hardest thing it claims to do, with the most complex realistic data. |
| **FedEx** | Follow one piece of data from where it's entered to every place it appears: lists, search, exports, emails (see "follow the data" in `edge-cases.md`). |
| **Garbage collector's** | Visit every screen and menu item one after another, checking the basics. |
| **Back alley** | Use the least-visited features: settings, export, help, legal pages, empty states. |
| **Supermodel** | Look only at the surface: layout, text, visual consistency, alignment. |
| **Antisocial** | Do the opposite of what's expected: cancel, go back, wrong order, invalid input. |
| **Obsessive-compulsive** | Repeat actions: double submit, save twice, undo and redo, reopen. |
| **Rained-out** | Start an operation, then cancel or interrupt it halfway. |
| **Saboteur** | Take away something the app depends on, but only inside your own sandbox, device or browser context: the network, a permission, a file it expects in its own data folder. |
| **Collector's** | Collect every output the product makes (emails to the test inbox, exports, notifications, logs) and check each one. |

## 4. Product coverage outline (SFDIPOT)

Coverage isn't only screens. At the start of Phase 2, check the inventory against the product elements from James Bach's Heuristic Test Strategy Model, and add coverage rows for anything missing:

| Element | Ask |
|---|---|
| **S**tructure | What is it made of? Packages, files, the build, configuration (the ship test in `packaging.md`). |
| **F**unction | What does it do? Every feature, including its error handling. |
| **D**ata | What does it process? Inputs, outputs, stored data, defaults, the life of each record (CRUD in `edge-cases.md`). |
| **I**nterfaces | How is it reached? The UI, API, CLI, imports and exports, integrations. |
| **P**latform | What does it depend on? Browsers, OS, devices, terminals, third-party services, the network. |
| **O**perations | How will it really be used? Personas, real workflows, how often, in what conditions (on a phone, on a bad network). |
| **T**ime | What changes over time? Timeouts, sessions expiring, concurrency, dates and time zones, long-running use. |

## 5. Session notes and debrief

Keep one file per session: `<run_dir>/sessions/S01-<short-name>.md`.

```markdown
# S01: Explore checkout with Stripe test cards
Charter: Explore checkout with declined, 3-D Secure and insufficient-funds test cards to discover whether a failed payment can always be recovered without paying twice.
Risks: R1 · Tours: rained-out, obsessive-compulsive
Time box: 45 min · Actual: 50 min · Tester: subagent S01
Setup: fresh account persona-s01; one product in the cart

## Notes
- 10:02 Declined card: clear message, cart kept.
- 10:09 Double-clicked Pay with the 3-D Secure card: two pending payments in the order history?

## Bugs (into findings.jsonl as unverified, source: exploratory)
- QA-014: two pending payments after a double click on Pay

## Issues (questions, blockers, what slowed testing)
- No test card for "card expires mid-checkout"

## Debrief (PROOF)
- Past: covered declined, 3-D Secure and double submit; not refunds.
- Results: 1 candidate finding (QA-014).
- Obstacles: no test card for expiry.
- Outlook: refunds need their own session (new charter in test-plan.md).
- Feelings: low confidence in double-submit protection on every payment button.
```

The debrief uses Jonathan Bach's PROOF headings: **P**ast, **R**esults, **O**bstacles, **O**utlook, **F**eelings. The "Feelings" line matters: a tester's unease about an area is a reason to plan another session there.

Then record the session:

- Bugs go into `findings.jsonl` with `source: exploratory` and `status: unverified`. They are verified in Phase 5 like everything else.
- Add one row per session to `coverage.csv`. Use `area`: the charter's area; `check`: `S01 exploratory: <short charter>`; and `risk_ids`: the charter's risks.
  - `fail` with finding ids if it found something
  - `pass` if it found nothing
  - `not_tested` with the reason if it was blocked
- Each "Outlook" item becomes a new charter, or a `not_tested` row with its reason.
