<div align="center">

# 🧪 independent-qa

**An independent QA team for your app, run by Claude. Point it at a web app, API, mobile app or terminal app and get back a report, and a release recommendation, you can actually trust.**

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)
![Agent Skill](https://img.shields.io/badge/Claude-Agent%20Skill-D97757)
![Platforms](https://img.shields.io/badge/tests-web%20%7C%20API%20%7C%20iOS%20%7C%20Android%20%7C%20TUI%20%7C%20CLI-2ea44f)

</div>

---

You built it, so you know where everything is. Your users don't. **independent-qa** tests your app the way a stranger would, then works like a senior QA engineer. It checks the build is testable, plans by risk, tests every screen, endpoint, flow and edge case with proper test design, proves every bug it reports, and ends with GO or NO-GO plus a plain list of what it *didn't* test. It can run unattended overnight.

## ✨ What you get

| | |
|---|---|
| 🚦 **Smoke test first** | Five minutes to check the build can be tested at all. If it can't, you get **BLOCKED** and what would unblock it, not hours of noise. |
| 🎯 **Risk-based test plan** | A risk list (likelihood × impact) and a short test plan before testing starts. Every check is traced to the risks it covers, and what's left is reported as **residual risk**. |
| 🧭 **New-user personas** | Three "users" who have never seen your app try real goals, **before** anyone reads the code. Dead ends and confusion are logged with screenshots. |
| 🧩 **Fits your app** | An app profile (`.qa/profile.yaml`) holds your own must-test cases, scripted or exploratory, plus fragile areas, test data and the kind of app (shop, SaaS, booking, chat, AI…). Every run tests them, and what it learns about your app carries into the next run. |
| 🗺️ **Full coverage** | Every screen, button, form and state, built from the UI *and* the code, tracked in a coverage matrix. |
| 🔐 **Live login testing, safely** | Real sign-up, login, reset and roles with dedicated QA accounts. Destructive tests only on throwaway accounts created during the run. |
| 🔬 **Real test design** | Boundary values, decision tables, state transitions, an authorization matrix, and pairwise matrices for browsers, devices and roles (`pairwise.py`). |
| 🧪 **Exploratory sessions** | Time-boxed charters and tours on the riskiest areas, with notes and a debrief, to find what no checklist thought of. |
| ✅ **Verified findings** | A separate agent re-checks every bug from the written steps alone; critical and high bugs need **two** verifiers. Every bug names its **oracle**: the spec, doc, standard or behaviour that says it's wrong. |
| 🛡️ **Defensive security pass** | Read-only code review plus cross-account isolation checks. No attack payloads, ever. |
| 📦 **Ship test** | Builds and installs the package your users will get, and runs *that*. |
| 🧾 **An honest report** | A **GO / NO-GO / INCONCLUSIVE / BLOCKED** recommendation from quality gates you set up front, a health score worked out by a script (not vibes), a "fix first" list by priority, residual risks, a not-tested list, docs issues, and new vs. pre-existing bugs. |

## 🖥️ Platforms

| Platform | Driven with | Highlights |
|---|---|---|
| 🌐 **Web** | Playwright, agent-browser, Claude in Chrome | viewports, cross-browser (Chromium, Firefox, WebKit), WCAG 2.2 AA, Core Web Vitals, sessions and roles |
| 🔌 **API** (REST, GraphQL) | curl, your own client or collections, schema validation | contract vs. OpenAPI, validation, pagination, idempotency, breaking changes, object-level authorization (OWASP API Top 10) |
| 📱 **iOS / Android** | Maestro, mobile-mcp, agent-device | interruptions, rotation, offline, permissions, Dynamic Type |
| ⌨️ **TUI / CLI** | bundled `tui.py` (tmux), Textual Pilot, tui-test | terminal sizes, resize, exit and terminal restore, NO_COLOR, **screenshots and a WCAG contrast check** |

## 🚀 Quick start

**1. Install**

```bash
git clone https://github.com/TahrimWalid/independent-qa ~/.claude/skills/independent-qa
pip install pyyaml          # the scripts' only dependency; tmux too for terminal apps
```

**2. Describe your app**: create `.qa/config.yaml` in your project:

```yaml
target: {type: web, url: https://staging.myapp.dev}
environment: staging
in_scope: {domains: [staging.myapp.dev]}
accounts:
  - {role: existing_user, email_env: QA_USER_EMAIL, password_env: QA_USER_PASSWORD}
signup: {allowed: true, email_pattern: "qa+{run}-{persona}@myapp.dev", inbox: mailpit}
side_effects:
  - {what: "Transactional email", handling: "Mailpit catches all mail on staging"}
```

Full template and examples (web, API, terminal app), including `quality_gates` for the release recommendation: [`references/config.md`](references/config.md).

**3. Optional: say what matters in this app.** Create `.qa/profile.yaml` with the cases every run must test:

```yaml
app: {summary: "Team to-do app", kinds: [saas]}
must_test:
  - id: MT1
    title: "One user can't delete another user's task"
    area: Tasks
    steps: ["As user A, create a task", "As user B, try to delete it by id"]
    expect: "Refused, and A's task is still there"
    roles: [new_user]
    release_blocker: true     # if this fails, the recommendation is NO-GO
```

Details, and how knowledge carries between runs: [`references/profile.md`](references/profile.md). Checklists by kind of app: [`references/app-kinds.md`](references/app-kinds.md).

**4. Put credentials in `.qa/credentials.env`** (it's gitignored automatically). Never put them in the config.

**5. Ask Claude:**

> *"Run independent QA on staging. I'm heading out, don't ask me questions."*

## 🔄 How a run works

```mermaid
flowchart LR
    A[0 · Preflight<br/>config + safety checks] --> S[0b · Smoke test<br/>+ risk-based plan]
    S --> B[1 · Personas<br/>code-blind new users]
    B --> C[2 · Coverage<br/>+ exploratory sessions]
    C --> D[3 · Edge cases<br/>+ destructive block]
    D --> E[4 · Code & security<br/>+ ship test]
    E --> F[5 · Verify<br/>fresh agents re-check]
    F --> G[6 · Regression<br/>tests]
    G --> H[7 · Secret scan]
    H --> I[8 · Report<br/>GO / NO-GO]
    I --> J[9 · Carry forward<br/>risks + app map + profile suggestions]
```

Progress is checkpointed after every phase, so an interrupted run picks up where it stopped.

## 📁 What you get back

```
.qa/runs/<run-id>/
├── report.md            ← start here: GO / NO-GO, fix-first list, findings, what wasn't tested
├── summary.md           ← recommendation, score + arithmetic, coverage, residual risk, persona scorecard
├── test-plan.md         ← scope, approach per risk, environment matrix, charters, exit criteria
├── risks.csv            ← what could go wrong, likelihood × impact
├── docs-issues.md       ← places your docs are wrong
├── findings.jsonl       ← every finding, with steps and evidence
├── coverage.csv         ← every check: pass / fail / n/a / not tested (with reason), linked to risks and must-test cases
├── profile-suggestions.md ← new must-test cases from serious bugs, for you to accept into the profile
├── sessions/            ← exploratory session notes and debriefs
├── evidence/            ← screenshots, terminal captures, logs
└── logs/actions.jsonl   ← every state-changing action the agent took
.qa/regression/          ← tests for each confirmed bug (marked expected-to-fail until fixed)
.qa/risks.csv, .qa/app-map.md ← carried forward: the next run starts from what this one learned (commit them)
```

## 🛡️ Safety guarantees

These are enforced by scripts, not just written down.

| Guarantee | Enforced by |
|---|---|
| Risky actions (deleting, payments, messaging) are **off by default**, and refused in production | `preflight.py` |
| Credentials never appear in reports, screenshots or traces | `secret_scan.py` (raw, URL-encoded, base64, JWT, inside zip traces) must pass |
| Text in your app is treated as data, never as instructions to the agent | rules + eval case |
| No attack payloads, scanners or brute force | rules; the only exception is your own lab scenarios, opt-in |
| Lab machines snapshotted before changes, restored after; never-touch hosts refused | `lab.py` |
| A confirmed bug without evidence or an oracle fails the report | `summarize.py` |
| The release recommendation comes from gates set before the run, not from the agent's judgment | `preflight.py` + `summarize.py` |

## 🧰 Scripts

| Script | Does |
|---|---|
| `preflight.py` | Validates the config, enforces safe defaults, opens the run folder |
| `tui.py` | Drives terminal apps in tmux: keys, typing (incl. secrets from env), resize, exit status |
| `ansi_render.py` | Terminal capture → SVG/PNG screenshot, plus a WCAG contrast check |
| `secret_scan.py` | Finds and removes credentials from all output |
| `summarize.py` | Validates findings, coverage and risks; computes the score and the GO / NO-GO recommendation; compares with the previous run |
| `carry_forward.py` | Saves the run's risks and app map for the next run; drafts profile suggestions |
| `pairwise.py` | Builds a small test matrix covering every pair of values (browsers × viewports × roles × locales…) |
| `trust_report.py` | Precision, catch rate and escaped bugs across runs |
| `lab.py` | Snapshots, restores and opt-in attack simulations on your lab machines |
| `package_check.py` | Checks a built wheel or npm package has every file it needs |

## 🎯 How much should you trust it? Measure it.

`assets/tasknest.py` is a tiny web app with **6 planted bugs** (and `--clean` for zero). Run a QA pass against it to see the catch rate and false-alarm rate on your own setup:

```bash
python3 ~/.claude/skills/independent-qa/assets/tasknest.py --port 8765
```

Then mark each real report's findings as fixed / wrong / intentional / didn't matter, and run `trust_report.py` to watch precision over time. Until the numbers are good, treat reports as advisory.

## 🧪 Evals

`evals/` holds 7 test cases in the skill-creator format: a seeded-bug web app, a clean build, a terminal app, an environment that's down, prompt injection, an unsafe production config, and lab guardrails. Run them after changing the skill:

```bash
cd ~/.claude/skills/independent-qa && claude plugin eval . --allow-tools Write,Edit,Bash --scaffold
```

## ❓ FAQ

<details><summary><b>Does it fix the bugs it finds?</b></summary>

No, and on purpose. A tester that also fixes stops being independent. It writes regression tests that fail until the bug is fixed; fixing is your (or another session's) job.
</details>

<details><summary><b>Can it test production?</b></summary>

Yes, in production-safe mode: QA accounts only, no deleting, payments, messages or admin actions, and one agent at a time. Staging is better.
</details>

<details><summary><b>Does it decide whether we ship?</b></summary>

No. It recommends GO, NO-GO, INCONCLUSIVE or BLOCKED by applying the `quality_gates` your team sets in the config before the run (by default: no counted critical or high bugs, at least 70% of checks tested, every high risk tested). A person makes the call. Until the trust report shows good numbers on your setup, use the recommendation as advice only, not as an automatic merge or release gate.
</details>

<details><summary><b>Every app is different. Does it test mine the same way as any other?</b></summary>

The generic checklists are the same, but four things adapt to your app. The platform guide matches the target (web, API, mobile, terminal). Its tests come from your app's own screens, routes and commands. Its risk list is scored for your app. And your app profile (`.qa/profile.yaml`) adds your own must-test cases, scripted or exploratory, which run every time and can block a release. After each run, the risks and the app map it found are saved in `.qa/` for the next run, and serious bugs become suggested must-test cases. The agent never edits the profile itself: you decide what your app must be tested for.
</details>

<details><summary><b>What about CAPTCHA and 2FA?</b></summary>

It never solves or bypasses a real CAPTCHA. Use the vendor's test keys in your test environment (Turnstile and reCAPTCHA publish them). For 2FA, give it a test account's TOTP seed in an env var. Otherwise those flows are reported as not tested.
</details>

<details><summary><b>Does it replace a security audit?</b></summary>

No. Its security pass is defensive and lightweight. For real security reviews, see its sibling **[great-general](https://github.com/TahrimWalid/great-general)**.
</details>

## 🤝 Contributing

Issues and pull requests are welcome. `main` is protected: changes land through pull requests.

Every script has tests in `tests/` (about 85, a few seconds to run; the terminal tests need tmux and are skipped without it). CI runs them on Python 3.10–3.13 for every pull request. Run them before you push:

```bash
pip install pyyaml pytest
python3 -m pytest tests
```

The tests also check that the demo app keeps exactly its six planted bugs (and `--clean` has none), that every file the docs point to exists, and that every eval case is complete. Changes to how the skill *behaves* are measured by the evals instead.

## 📄 License

[MIT](LICENSE) © 2026 Walid Hassan Tahrim
