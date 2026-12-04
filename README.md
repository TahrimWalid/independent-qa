<div align="center">

# 🧪 independent-qa

**An independent QA team for your app, run by Claude. Point it at a web app, mobile app or terminal app and get back a report you can actually trust.**

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)
![Agent Skill](https://img.shields.io/badge/Claude-Agent%20Skill-D97757)
![Platforms](https://img.shields.io/badge/tests-web%20%7C%20iOS%20%7C%20Android%20%7C%20TUI%20%7C%20CLI-2ea44f)

</div>

---

You built it, so you know where everything is. Your users don't. **independent-qa** tests your app the way a stranger would. Then it tests every screen, flow and edge case, proves every bug it reports, and tells you plainly what it *didn't* test. It can run unattended overnight.

## ✨ What you get

| | |
|---|---|
| 🧭 **New-user personas** | Three "users" who have never seen your app try real goals, **before** anyone reads the code. Dead ends and confusion are logged with screenshots. |
| 🗺️ **Full coverage** | Every screen, button, form and state, built from the UI *and* the code, tracked in a coverage matrix. |
| 🔐 **Live login testing, safely** | Real sign-up, login, reset and roles with dedicated QA accounts. Destructive tests only on throwaway accounts created during the run. |
| ✅ **Verified findings** | A separate agent re-checks every bug from the written steps alone; critical and high bugs need **two** verifiers. |
| 🛡️ **Defensive security pass** | Read-only code review plus cross-account isolation checks. No attack payloads, ever. |
| 📦 **Ship test** | Builds and installs the package your users will get, and runs *that*. |
| 🧾 **An honest report** | A health score worked out by a script (not vibes), a "fix first" list, a not-tested list, docs issues, and new vs. pre-existing bugs. |

## 🖥️ Platforms

| Platform | Driven with | Highlights |
|---|---|---|
| 🌐 **Web** | Playwright, agent-browser, Claude in Chrome | viewports, keyboard-only, axe accessibility scan, sessions and roles |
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

Full template and examples (web, terminal app): [`references/config.md`](references/config.md).

**3. Put credentials in `.qa/credentials.env`** (it's gitignored automatically). Never put them in the config.

**4. Ask Claude:**

> *"Run independent QA on staging. I'm heading out, don't ask me questions."*

## 🔄 How a run works

```mermaid
flowchart LR
    A[0 · Preflight<br/>config + safety checks] --> B[1 · Personas<br/>code-blind new users]
    B --> C[2 · Coverage<br/>every screen & state]
    C --> D[3 · Edge cases<br/>+ destructive block]
    D --> E[4 · Code & security<br/>+ ship test]
    E --> F[5 · Verify<br/>fresh agents re-check]
    F --> G[6 · Regression<br/>tests]
    G --> H[7 · Secret scan]
    H --> I[8 · Report]
```

Progress is checkpointed after every phase, so an interrupted run picks up where it stopped.

## 📁 What you get back

```
.qa/runs/<run-id>/
├── report.md            ← start here: verdict, fix-first list, findings, what wasn't tested
├── summary.md           ← score + arithmetic, coverage, persona scorecard
├── docs-issues.md       ← places your docs are wrong
├── findings.jsonl       ← every finding, with steps and evidence
├── coverage.csv         ← every check: pass / fail / n/a / not tested (with reason)
├── evidence/            ← screenshots, terminal captures, logs
└── logs/actions.jsonl   ← every state-changing action the agent took
.qa/regression/          ← tests for each confirmed bug (marked expected-to-fail until fixed)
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
| A confirmed bug without evidence fails the report | `summarize.py` |

## 🧰 Scripts

| Script | Does |
|---|---|
| `preflight.py` | Validates the config, enforces safe defaults, opens the run folder |
| `tui.py` | Drives terminal apps in tmux: keys, typing (incl. secrets from env), resize, exit status |
| `ansi_render.py` | Terminal capture → SVG/PNG screenshot, plus a WCAG contrast check |
| `secret_scan.py` | Finds and removes credentials from all output |
| `summarize.py` | Validates findings, computes the score, compares with the previous run |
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

`evals/` holds 6 test cases in the skill-creator format: a seeded-bug web app, a clean build, a terminal app, prompt injection, an unsafe production config, and lab guardrails. Run them after changing the skill:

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

<details><summary><b>What about CAPTCHA and 2FA?</b></summary>

It never solves or bypasses a real CAPTCHA. Use the vendor's test keys in your test environment (Turnstile and reCAPTCHA publish them). For 2FA, give it a test account's TOTP seed in an env var. Otherwise those flows are reported as not tested.
</details>

<details><summary><b>Does it replace a security audit?</b></summary>

No. Its security pass is defensive and lightweight. For real security reviews, see its sibling **[great-general](https://github.com/TahrimWalid/great-general)**.
</details>

## 🤝 Contributing

Issues and pull requests are welcome. `main` is protected: changes land through pull requests.

Every script has tests in `tests/` (about 60, a few seconds to run; the terminal tests need tmux and are skipped without it). CI runs them on Python 3.10–3.13 for every pull request. Run them before you push:

```bash
pip install pyyaml pytest
python3 -m pytest tests
```

The tests also check that the demo app keeps exactly its six planted bugs (and `--clean` has none), that every file the docs point to exists, and that every eval case is complete. Changes to how the skill *behaves* are measured by the evals instead.

## 📄 License

[MIT](LICENSE) © 2026 Walid Hassan Tahrim
