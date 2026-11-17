# Findings, verification and the report

Contents: findings.jsonl schema · writing a finding · severity · coverage.csv · verification protocol · re-test rounds · report.md template · how the score works · measuring trust over time

## findings.jsonl (one JSON object per line)

```json
{"id": "QA-001",
 "title": "Default-target dialog hides its input in a 40x12 terminal; typed text is invisible",
 "severity": "low",
 "status": "confirmed",
 "kind": "visual",
 "source": "coverage",
 "where": "First-run setup > Default target dialog",
 "role": "n/a",
 "platform": "tmux 40x12, TERM=xterm-256color",
 "steps": ["Start with an empty KRATOS_HOME in a 40x12 terminal", "keys: y", "type: 10.0.0.5"],
 "expected": "Input box and key hints visible or reachable by scrolling",
 "actual": "No input box, hint or scrollbar; typed text only appears after resizing to 80x24",
 "evidence": ["evidence/qa-001-target-40x12.txt", "evidence/qa-001-target-80x24.txt"],
 "repro": "2/2",
 "verifiers": 1,
 "introduced": "unknown",
 "fingerprint": "tui:setup:default-target:hidden-input:small-terminal",
 "class": "dialogs not scrollable in small terminals",
 "likely_cause": "Dialog content has a fixed height with overflow hidden instead of scroll",
 "heuristic": "Nielsen 1",
 "regression_test": ".qa/regression/tui/test_qa_001.py",
 "disposition": null}
```

Allowed values for each field:

| Field | Values |
|---|---|
| `severity` | critical, high, medium, low |
| `status` | unverified (while testing), then confirmed, intermittent or not_reproduced |
| `kind` | functional, ux, accessibility, security, performance, content, data, crash, visual, docs (a document says something that isn't true; these also go into `docs-issues.md`) |
| `source` | persona, coverage, edge, code, destructive |
| `repro` | attempts that reproduced it / attempts made, e.g. `2/2`, `1/3` |

Evidence paths are relative to the run directory. `summarize.py` rejects a confirmed finding without steps or with missing evidence files.

The fields below the ones listed in the table are optional, except as noted:

| Field | Meaning |
|---|---|
| `verifiers` | How many **independent** verifiers reproduced it. Confirmed critical/high findings need at least 2. |
| `introduced` | `new` (not on the base build or the previous run), `pre_existing` (already there), or `unknown`. In diff mode, check the base build before blaming the change. |
| `fingerprint` | A stable key for the same bug across runs: platform:area:screen:symptom. Used by `summarize.py --previous`. |
| `class` | The pattern, when one bug is an instance of a wider problem. Look for other instances and list them all, so the fix covers the class. |
| `likely_cause` | One sentence, only if the evidence supports it (a stack trace, a console error, an obvious CSS rule). Never guess. |
| `disposition` | Filled in **by a human** after review: `fixed`, `wrong`, `intentional` or `didnt_matter`. It feeds `trust_report.py`. |
| `confidence` | 0–1. **Required for `kind: security`** (see `security.md` §4). Security findings below 0.8 are listed as "needs review" and not counted in the score. |

## Writing a finding

Keep each finding short and actionable: **what is wrong, what triggers it, and what was expected**. Titles name the symptom and where it happens ("Deleted task still counted on dashboard"), not a guess at the cause. Evidence beats assertion: cite the command output, screenshot, status code or log line. Don't write "probably" in `actual`.

## Severity

| Severity | Use for |
|---|---|
| **critical** | Data loss or corruption; another user's or real customer data exposed; security exposure; nobody can sign up, log in or do the core action; wrong money amounts; a broken terminal after quitting a CLI tool that scripts depend on. |
| **high** | A main flow broken or blocked for some users; wrong data shown; a crash with no recovery; a persona couldn't finish onboarding or the core action; an accessibility blocker on a main flow; a TUI leaving the terminal unusable. |
| **medium** | Broken but with a workaround; a dead end on a secondary goal; confusing errors; inconsistent data between screens; a serious accessibility issue on a secondary flow. |
| **low** | Cosmetic issues, copy problems, minor inconsistencies, problems only in unusual setups (tiny terminals, rare locales). |

Judge impact on a real user, not how interesting the bug is. Note in the finding when something only happens in an unusual setup.

## coverage.csv

`area,check,result,finding_ids,note`

- **result:** `pass | fail | na | not_tested`.
- Every `fail` lists its finding id(s), separated by spaces or semicolons.
- Every `not_tested` has a reason in `note`: "time budget", "captcha blocks testing", "no model configured", "environment unavailable"…
- `na` is for checks that don't apply (e.g. mouse support in an app with none). Don't use it to hide work that wasn't done.

## Verification protocol (Phase 5)

The person who found a bug is the worst judge of it: self-evaluation is consistently too lenient, which is why this skill separates finding from verifying.

1. Give a **fresh verifier subagent** only, for each finding: title, platform/viewport/size, account role, steps, expected. No screenshots, no reasoning, no other findings. If you can't spawn subagents, verify yourself from a fresh browser context or terminal session, following the written steps literally.
   - **Critical and high findings need two independent verifiers** (two separate fresh subagents, or two separate fresh-context passes) who both reproduce it. Record the number in `verifiers`. This mirrors how Anthropic's own code review only posts a finding after separate verifier agents agree it is real; a wrong critical finding costs the most trust.
2. The verifier tries twice from a clean state.
   - 2/2 → `confirmed`.
   - 1/2 → a third attempt: then `intermittent` with `1/3` or `2/3`.
   - 0/2 → `not_reproduced`, kept in the file and listed under "Unconfirmed observations".
3. The verifier also checks the finding isn't caused by the test itself: data left by an earlier persona, rate limiting triggered by the run, a sandbox missing a dependency, an unusual terminal size reported as a general bug.
4. If the verifier needed a step that wasn't written down, rewrite the steps. Someone must be able to follow them cold.
5. Persona findings: the verifier confirms the observable fact (the button really isn't reachable from the dashboard), not the persona's feelings.

## Re-test rounds (after the developer fixes things)

When asked to re-test:

1. Run with `scope.mode: diff` against the commit that was tested last time.
2. Re-check every previously confirmed finding, plus the coverage rows in changed areas.
3. Use `summarize.py <run> --previous <last_run>`. Only genuinely new problems are reported as new, and "not reported this run" is checked against coverage before anything is called fixed.

Cap re-test rounds at three for the same change. If problems keep reappearing, report the pattern (the `class`) instead of looping.

## report.md template

Write `<run_dir>/report.md`. Paste `summary.md` (from `summarize.py`) in as the Summary section, unedited.

```markdown
# QA report: <app> · <environment> · <date>

## Verdict
2–4 sentences: is this ready for real users? The 3 things to fix first.
This is a recommendation. A person owns the decision to ship.

## Summary
<summary.md: score + arithmetic, counts, the "Fix first" list (top 10 by severity; `--top N` to change), coverage,
independence, not-tested list, persona scorecard, model/API spend>

Docs problems are listed separately in docs-issues.md, which summarize.py writes from the `kind: docs` findings.

## Run details
- Build: git <sha> (<branch>, dirty: yes/no), app version <...>  (from run.json)
- Environment, target, depth, duration, tools and versions
- Assumptions made (especially if unattended), side effects and how they were contained
- Accounts created by this run, and cleanup status

## Findings
Ordered by severity, then by area. For each: id, title, severity, kind, where, role/platform,
steps, expected, actual, evidence links, verification (repro), regression test path.

## New-user experience (simulated)
Per persona: goals table, worst moments, quotes from the think-aloud log, Nielsen tags.
State clearly: simulated users, not real-user data.

## Code-level results
Test suite results, flaky tests, critical flows with no automated test, property/mutation results.

## Unconfirmed observations
Findings with status not_reproduced, and anything seen but not checked.

## Security
Counted security findings first, then "Security notes, needs review" (confidence below 0.8, or anything that
needs a specialist). Each one is described, not probed further. Note which of /security-review, the GitHub Action or
Claude Security already ran, and which of their findings matched.

## Appendix
Inventory, full coverage matrix, secret-scan result (files redacted/deleted), cleanup list.
```

## How the score works

`summarize.py` computes the score. Don't compute or change it by hand.

1. Start at 100.
2. Subtract per **confirmed or intermittent** finding: critical −25, high −10, medium −3, low −1 (all lows together cost at most −10).
3. Subtract 10 more if fewer than 70% of applicable checks were tested.
4. The score can't go below 0.

Not-reproduced findings and simulated persona results never change the score; persona results get their own scorecard. A score is only comparable between runs with the same target and depth. Always show the arithmetic.

## Measuring trust over time

A tester earns trust by being measured, the same way Anthropic's code-review team tracks how each comment was received and runs its reviewer on known-clean changes to count the noise.

- **Precision.** After a human reviews a report, they set `disposition` on each finding. `scripts/trust_report.py` turns this into the share of findings that were real and worth fixing.
- **Recall.** Calibration runs on seeded bugs (`calibration: {seeded: N}` in the config; afterwards a human adds `"found": M` to `run.json`) give a catch rate.
- **Noise.** Runs on a known-clean build (`calibration: {clean_build: true}`) count false alarms.
- **Escapes.** Add bugs that users found and QA missed to `.qa/escaped.jsonl`, and turn each one into an eval case for the skill, so the same miss is caught from then on.
