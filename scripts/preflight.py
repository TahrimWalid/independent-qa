#!/usr/bin/env python3
"""Validate the QA config, check safety rules, and create the run directory.

Usage:
  preflight.py [--config .qa/config.yaml] [--profile .qa/profile.yaml] [--root .]

On success, prints a JSON summary including "run_dir" and exits 0. The run
directory holds run.json, progress.md, the empty findings.jsonl, coverage.csv
and persona_goals.csv, risks.csv, and a test-plan.md template to fill in.

The app profile (.qa/profile.yaml, optional; references/profile.md) says what
this particular app is and which cases must be tested on every run. Preflight
validates it and copies the cases that apply to this run (by depth, target type
and roles) into run.json "must_test"; summarize.py then requires each one in
coverage.csv. Risks carried forward from earlier runs (.qa/risks.csv) are copied
into the new risks.csv as a starting point.
On any error, nothing is created; the errors say exactly what to fix, and it exits 1.
Secret values are never printed: environment variables are only reported as set/missing.
Requires PyYAML (pip install pyyaml).
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

TARGET_TYPES = {"web", "api", "ios", "android", "tui", "cli"}
ENVIRONMENTS = {"local", "staging", "production"}
DEPTHS = {"quick", "standard", "exhaustive"}

# Safe defaults: anything not set explicitly gets these values.
SAFE_ACTIONS = {
    "create_data": True,
    "edit_data": "own_only",
    "delete_data": "none",
    "payments": "none",
    "send_messages": "none",
    "destructive_account_tests": False,
    "admin_actions": False,
}
ALLOWED_VALUES = {
    "create_data": {True, False},
    "edit_data": {"none", "own_only"},
    "delete_data": {"none", "own_only"},
    "payments": {"none", "test_mode"},
    "send_messages": {"none", "test_inboxes_only"},
    "destructive_account_tests": {True, False},
    "admin_actions": {True, False},
}
# What production mode forbids, whatever the config says.
PRODUCTION_FORBIDDEN = {
    "delete_data": "none",
    "payments": "none",
    "send_messages": "none",
    "destructive_account_tests": False,
    "admin_actions": False,
}
DEFAULT_LIMITS = {"max_hours": 8, "max_requests_per_second": 2, "parallel_agents": 3, "per_screen_minutes": 20}
# Exit criteria for the release recommendation summarize.py computes (references/test-strategy.md §6).
# max_*: counted findings allowed per severity (None = no limit).
DEFAULT_GATES = {"max_critical": 0, "max_high": 0, "max_medium": None, "max_low": None,
                 "min_coverage": 0.7, "high_risks_tested": True, "must_tests_run": True}
BROWSERS = {"chromium", "firefox", "webkit"}
SIZE_RE = re.compile(r"^\d+x\d+$")
TOOLS = ["tmux", "node", "npx", "playwright", "agent-browser", "maestro", "adb", "xcrun", "git", "python3",
         "curl", "lighthouse"]

COVERAGE_HEADER = "area,check,result,finding_ids,note,risk_ids,case_ids\n"
RISKS_HEADER = "id,area,risk,likelihood,impact,note\n"
PERSONA_HEADER = "persona,goal,result,steps,dead_ends,backtracks,steps_to_first_value,notes\n"

# --- app profile (references/profile.md) ---------------------------------------------
# Kinds of app with a checklist in references/app-kinds.md (one "## <kind>" heading each).
APP_KINDS = ["commerce", "saas", "marketplace", "booking", "fintech", "health", "social", "messaging", "content",
             "files", "data", "devtool", "ai", "game", "iot", "education"]
PROFILE_KEYS = {"app", "must_test", "fragile_areas", "test_data"}
APP_KEYS = {"name", "summary", "kinds", "users", "core_journeys"}
CASE_KEYS = {"id", "title", "area", "steps", "charter", "expect", "release_blocker", "roles", "depths",
             "platforms", "data", "note"}
CASE_ID_RE = re.compile(r"^MT\d+$")
PSEUDO_ROLES = {"logged_out", "new_user"}  # roles a case may name besides the configured accounts
PROGRESS_TEMPLATE = """# Progress: {run_id}

Tick each phase when it is finished. If the run stops, resume from the first unticked phase.

- [x] 0. Preflight (preflight.py passed)
- [ ] 0b. Smoke test + test strategy (smoke in run.json, risks.csv, test-plan.md)
- [ ] 1. Cold-start persona pass (code-blind)
- [ ] 2. Inventory + coverage pass (+ must-test cases from the profile, exploratory sessions on high risks)
- [ ] 3. Edge cases + destructive block (throwaway accounts only, last)
- [ ] 4. Code-level pass incl. security review (report-only)
- [ ] 4b. Ship test (build, check, install, run the package)
- [ ] 5. Verification pass (independent)
- [ ] 6. Regression tests
- [ ] 7. Secret scan (secret_scan.py --fix exits 0)
- [ ] 8. Report (summarize.py passes, report.md written, carry_forward.py run)
- [ ] 9. Cleanup (created data removed or listed)

## Notes / where I stopped
"""
TEST_PLAN_TEMPLATE = """# Test plan: {run_id}

Target: {target} · Environment: {environment} · Depth: {depth} · Time budget: {max_hours} h

Write this before testing starts (references/test-strategy.md §4), in proportion to the depth, and update it
when the plan changes. A reviewer should be able to disagree with it in two minutes.

## Scope
- In scope:
- Out of scope, and why:

## Risks and approach
The full list is in risks.csv. How each high risk will be tested:

| Risk | Level | Technique or charter | Data and accounts |
|---|---|---|---|

## Must-test cases (from the app profile)
{must_test}

## Environment matrix
Browsers × viewports × roles × locales, devices or terminal sizes (scripts/pairwise.py when combinations multiply).

## Exploratory charters
- Explore <area> with <resources> to discover <information>

## Test data
- Accounts by role, records to create, boundary and realistic values

## Entry criteria
- Smoke test passed (run.json "smoke")

## Exit criteria (quality gates, from run.json)
{gates}

## Time budget
| Phase | Minutes |
|---|---|

## Assumptions and open questions
-
"""


def as_list(value, name: str, errors: list[str]) -> list:
    """Return value as a list, recording an error if it is something else (a bare string, a mapping...)."""
    if value is None:
        return []
    if not isinstance(value, list):
        errors.append(f"{name} must be a list (e.g. [a, b]); got {type(value).__name__} {value!r}")
        return []
    return value


def as_dict(value, name: str, errors: list[str]) -> dict:
    """Return value as a mapping, recording an error if it is something else."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        errors.append(f"{name} must be a mapping (key: value); got {type(value).__name__}")
        return {}
    return value


def git(root: Path, *args: str) -> str | None:
    try:
        out = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=10)
        return out.stdout.strip() if out.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def str_list(value, name: str, errors: list[str]) -> list[str]:
    """A list of non-empty strings, or an error."""
    items = as_list(value, name, errors)
    bad = [x for x in items if not isinstance(x, str) or not x.strip()]
    if bad:
        errors.append(f"{name} must be a list of non-empty strings; got {bad[0]!r}")
        return []
    return items


def load_profile(path: Path, yaml, ttype, depth, roles: set, errors: list[str], warnings: list[str]):
    """Validate the app profile. Returns (profile, raw text, cases that apply to this run, skipped cases)."""
    if not path.exists():
        warnings.append(f"no app profile at {path.name}: the run uses only the generic checklists. Add one to make "
                        "every run test this app's own must-test cases (references/profile.md); the run will "
                        "draft one in profile-suggestions.md")
        return None, "", [], []
    raw = path.read_text()
    try:
        prof = yaml.safe_load(raw) or {}
    except yaml.YAMLError as e:
        errors.append(f"profile is not valid YAML: {e}")
        return None, raw, [], []
    if not isinstance(prof, dict):
        errors.append(f"profile must be a YAML mapping (app:, must_test:, ...); got {type(prof).__name__}")
        return None, raw, [], []
    for k in sorted(set(prof) - PROFILE_KEYS):
        errors.append(f"profile: '{k}' is not a known key; known: {sorted(PROFILE_KEYS)}")

    app = as_dict(prof.get("app"), "profile app", errors)
    for k in sorted(set(app) - APP_KEYS):
        errors.append(f"profile app.{k} is not a known key; known: {sorted(APP_KEYS)}")
    for k in ("name", "summary"):
        if k in app and (not isinstance(app[k], str) or not app[k].strip()):
            errors.append(f"profile app.{k} must be a non-empty string")
    for k in ("users", "core_journeys"):
        str_list(app.get(k), f"profile app.{k}", errors)
    for kind in str_list(app.get("kinds"), "profile app.kinds", errors):
        if kind not in APP_KINDS:
            errors.append(f"profile app.kinds: '{kind}' is not a known kind; known: {APP_KINDS} "
                          "(references/app-kinds.md). Leave it out if none fits")

    for i, fa in enumerate(as_list(prof.get("fragile_areas"), "profile fragile_areas", errors)):
        if not isinstance(fa, dict) or not str(fa.get("area") or "").strip() or not str(fa.get("note") or "").strip():
            errors.append(f"profile fragile_areas[{i}] needs 'area' and 'note' (what went wrong there before)")
    str_list(prof.get("test_data"), "profile test_data", errors)

    applies, skipped, seen = [], [], set()
    for i, case in enumerate(as_list(prof.get("must_test"), "profile must_test", errors)):
        if not isinstance(case, dict):
            errors.append(f"profile must_test[{i}] must be a mapping with id, title, area and steps or a charter")
            continue
        cid = case.get("id")
        where = f"profile must_test {cid}" if isinstance(cid, str) else f"profile must_test[{i}]"
        if not isinstance(cid, str) or not CASE_ID_RE.match(cid):
            errors.append(f"{where}: id must look like MT1")
        elif cid in seen:
            errors.append(f"{where}: id is used more than once")
        seen.add(cid)
        for k in sorted(set(case) - CASE_KEYS):
            errors.append(f"{where}: '{k}' is not a known key; known: {sorted(CASE_KEYS)}")
        for k in ("title", "area"):
            if not isinstance(case.get(k), str) or not case[k].strip():
                errors.append(f"{where}: '{k}' must be a non-empty string")
        steps = str_list(case.get("steps"), f"{where} steps", errors)
        charter = case.get("charter")
        if charter is not None and (not isinstance(charter, str) or not charter.strip()):
            errors.append(f"{where}: charter must be one sentence (Explore <area> with <resources> to discover <information>)")
        if bool(steps) == bool(charter):
            errors.append(f"{where}: give either 'steps' (a scripted case) or a 'charter' (an exploratory session), not "
                          "both or neither")
        if steps and (not isinstance(case.get("expect"), str) or not case["expect"].strip()):
            errors.append(f"{where}: a case with steps needs 'expect': what should happen")
        if not isinstance(case.get("release_blocker", False), bool):
            errors.append(f"{where}: release_blocker must be true or false")
        for k in ("data", "note"):
            if k in case and not isinstance(case[k], str):
                errors.append(f"{where}: '{k}' must be a string")
        case_roles = str_list(case.get("roles"), f"{where} roles", errors)
        for r in case_roles:
            if r not in roles and r not in PSEUDO_ROLES:
                errors.append(f"{where}: role '{r}' is not in the config's accounts; use one of "
                              f"{sorted(roles | PSEUDO_ROLES)}")
        depths = str_list(case.get("depths"), f"{where} depths", errors)
        for d in depths:
            if d not in DEPTHS:
                errors.append(f"{where}: depths entry '{d}' must be one of {sorted(DEPTHS)}")
        platforms = str_list(case.get("platforms"), f"{where} platforms", errors)
        for t in platforms:
            if t not in TARGET_TYPES:
                errors.append(f"{where}: platforms entry '{t}' must be one of {sorted(TARGET_TYPES)}")
        if depths and depth not in depths:
            skipped.append({"id": cid, "reason": f"runs only at depth {', '.join(depths)}"})
        elif platforms and ttype not in platforms:
            skipped.append({"id": cid, "reason": f"only for {', '.join(platforms)} targets"})
        else:
            applies.append({k: case[k] for k in ("id", "title", "area", "steps", "charter", "expect", "release_blocker",
                                                  "roles", "data", "note") if k in case})
    if prof.get("must_test") is not None and not applies and not skipped and not errors:
        warnings.append("profile must_test is empty: list the cases this app must pass on every run")
    return prof, raw, applies, skipped


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=".qa/config.yaml")
    ap.add_argument("--profile", default=".qa/profile.yaml", help="the app profile (optional; references/profile.md)")
    ap.add_argument("--root", default=".", help="project root (where .qa/ lives)")
    a = ap.parse_args()

    try:
        import yaml  # type: ignore
    except ImportError:
        print("preflight.py: PyYAML is required: pip install pyyaml", file=sys.stderr)
        return 1

    root = Path(a.root).resolve()
    cfg_path = (root / a.config) if not Path(a.config).is_absolute() else Path(a.config)
    if not cfg_path.exists():
        print(json.dumps({"ok": False, "errors": [
            f"config not found at {cfg_path}. Copy the template from references/config.md to .qa/config.yaml and fill it in."]}, indent=2))
        return 1
    raw = cfg_path.read_text()
    try:
        cfg = yaml.safe_load(raw) or {}
    except yaml.YAMLError as e:
        print(json.dumps({"ok": False, "errors": [f"config is not valid YAML: {e}"]}, indent=2))
        return 1

    if not isinstance(cfg, dict):
        print(json.dumps({"ok": False, "errors": [
            f"config must be a YAML mapping (target:, environment:, ...); got {type(cfg).__name__}"]}, indent=2))
        return 1

    errors: list[str] = []
    warnings: list[str] = []

    # --- target -----------------------------------------------------------
    target = as_dict(cfg.get("target"), "target", errors)
    ttype = target.get("type")
    if ttype not in TARGET_TYPES:
        errors.append(f"target.type must be one of {sorted(TARGET_TYPES)}; got {ttype!r}")
    env_name = cfg.get("environment")
    if env_name not in ENVIRONMENTS:
        errors.append(f"environment must be one of {sorted(ENVIRONMENTS)}; got {env_name!r}")
    prod = env_name == "production"
    depth = cfg.get("depth", "standard")
    if depth not in DEPTHS:
        errors.append(f"depth must be one of {sorted(DEPTHS)}; got {depth!r}")

    in_scope = as_dict(cfg.get("in_scope"), "in_scope", errors)
    domains = [str(d).lower() for d in as_list(in_scope.get("domains"), "in_scope.domains", errors)]
    hosts = [str(h).lower() for h in as_list(in_scope.get("hosts"), "in_scope.hosts", errors)]

    if ttype in ("web", "api"):
        key = "url" if ttype == "web" else "base_url"
        url = target.get(key)
        host = urlparse(url).hostname if isinstance(url, str) else None
        if not url or not isinstance(url, str) or urlparse(url).scheme not in ("http", "https") or not host:
            errors.append(f"target.{key} must be a full http(s) URL for a {ttype} target")
        elif host.lower() not in domains:
            errors.append(f"target.{key} host '{host}' is not listed in in_scope.domains; add it (and any auth/API domains the login uses)")
    if ttype == "api":
        spec = target.get("spec")
        if spec is not None and not isinstance(spec, str):
            errors.append("target.spec must be a path or URL to the OpenAPI / GraphQL schema")
        elif isinstance(spec, str) and "://" not in spec and not (root / spec).exists():
            errors.append(f"target.spec not found: {spec}")
    if ttype in ("ios", "android"):
        if not (target.get("app_build") or target.get("app_id")):
            errors.append("mobile targets need target.app_build (path to .app/.apk/.ipa) or target.app_id (installed bundle id / package)")
        if target.get("app_build") and not (root / str(target["app_build"])).exists():
            errors.append(f"target.app_build not found: {target['app_build']}")
        if not domains:
            warnings.append("in_scope.domains is empty: list the backend/API domains the app talks to, so login and form data only go there")
    if ttype in ("tui", "cli"):
        cmd = target.get("command")
        if not cmd or not isinstance(cmd, list) or not all(isinstance(c, (str, int, float)) for c in cmd):
            errors.append('target.command must be a list of strings, e.g. ["python", "-m", "myapp"]')
        if not target.get("home_env"):
            warnings.append("target.home_env not set: the run will isolate HOME and XDG_* dirs; if the app has its own data-dir variable (e.g. MYAPP_HOME), set home_env so it is isolated too")
        if not hosts and not domains:
            warnings.append("in_scope.hosts is empty: if the app connects to machines or services, list the only ones it may touch (e.g. 127.0.0.1, a disposable container)")

    # --- accounts and secrets ---------------------------------------------
    accounts = cfg.get("accounts")
    if accounts is None:
        if ttype in ("web", "api", "ios", "android"):
            errors.append("accounts is missing; list QA accounts by role, or write `accounts: []` if the app has no login")
        accounts = []
    accounts = as_list(accounts, "accounts", errors)
    env_status: dict[str, str] = {}
    secret_values: list[str] = []
    roles = set()
    for i, acct in enumerate(accounts):
        if not isinstance(acct, dict):
            errors.append(f"accounts[{i}] must be a mapping like {{role: ..., email_env: ..., password_env: ...}}")
            continue
        role = acct.get("role") or f"#{i}"
        if role in roles:
            errors.append(f"accounts: role '{role}' appears twice")
        roles.add(role)
        for key, val in acct.items():
            if isinstance(key, str) and key.endswith("_env"):
                if not isinstance(val, str) or not val:
                    errors.append(f"account '{role}': {key} must be the NAME of an environment variable")
                    continue
                is_set = val in os.environ and os.environ[val] != ""
                env_status[val] = "set" if is_set else "missing"
                if not is_set:
                    errors.append(f"account '{role}': environment variable {val} ({key}) is not set")
                if is_set and key not in ("email_env", "username_env"):
                    secret_values.append(os.environ[val])
            elif key in ("password", "secret", "token", "totp_secret"):
                errors.append(f"account '{role}': '{key}' is written in the config. Put it in an env var and use {key}_env instead")
    for name in as_list(cfg.get("extra_secret_env"), "extra_secret_env", errors):
        if not isinstance(name, str) or not name:
            errors.append(f"extra_secret_env entries must be environment variable names; got {name!r}")
            continue
        is_set = name in os.environ and os.environ[name] != ""
        env_status[name] = "set" if is_set else "missing"
        if not is_set:
            errors.append(f"extra_secret_env: {name} is not set")
        else:
            secret_values.append(os.environ[name])
    for val in secret_values:
        if len(val) >= 6 and val in raw:
            errors.append("a secret value appears literally in the config file; remove it and keep secrets only in env vars or an untracked credentials file")
            break

    # --- app profile ----------------------------------------------------------------
    profile_path = (root / a.profile) if not Path(a.profile).is_absolute() else Path(a.profile)
    profile, profile_raw, must_test, must_test_skipped = load_profile(
        profile_path, yaml, ttype, depth, {str(r) for r in roles}, errors, warnings)
    for val in secret_values:
        if len(val) >= 6 and val in profile_raw:
            errors.append("a secret value appears literally in the profile; profiles are committed, so refer to "
                          "accounts by role instead")
            break
    carried = Path(root / ".qa" / "risks.csv")
    carried_rows: list[str] = []
    if carried.exists():
        lines = carried.read_text().splitlines()
        if not lines or lines[0].strip() != RISKS_HEADER.strip():
            errors.append(f".qa/risks.csv must start with the header {RISKS_HEADER.strip()} (carry_forward.py writes it)")
        else:
            carried_rows = [line for line in lines[1:] if line.strip()]
    app_map = root / ".qa" / "app-map.md"

    signup = as_dict(cfg.get("signup"), "signup", errors)
    if signup.get("allowed"):
        pattern = str(signup.get("email_pattern") or "")
        if "{run}" not in pattern or "{persona}" not in pattern:
            errors.append('signup.email_pattern must contain {run} and {persona} so every persona gets a fresh, unique account (e.g. "qa+{run}-{persona}@example.com")')
        if (signup.get("inbox") or "none") == "none":
            warnings.append("signup.inbox is none: email verification cannot be completed; those steps will be marked not tested")
        if prod:
            warnings.append("signup is allowed in production: each run creates real accounts; make sure your team can identify and remove them")

    hurdles = as_dict(cfg.get("auth_hurdles"), "auth_hurdles", errors)
    if hurdles.get("captcha") == "blocks_testing":
        warnings.append("captcha blocks testing: sign-up/login flows behind it will be marked not tested. Use the vendor's test keys in this environment to test them.")

    # --- allowed actions ----------------------------------------------------
    actions = dict(SAFE_ACTIONS)
    for k, v in as_dict(cfg.get("allowed_actions"), "allowed_actions", errors).items():
        if k not in ALLOWED_VALUES:
            errors.append(f"allowed_actions.{k} is not a known action; known: {sorted(ALLOWED_VALUES)}")
            continue
        if v not in ALLOWED_VALUES[k]:
            errors.append(f"allowed_actions.{k} must be one of {sorted(map(str, ALLOWED_VALUES[k]))}; got {v!r}")
            continue
        actions[k] = v
    if prod:
        for k, safe in PRODUCTION_FORBIDDEN.items():
            if actions[k] != safe:
                errors.append(f"environment is production: allowed_actions.{k} must be {safe!r} (got {actions[k]!r}). Run these tests on staging.")

    # --- side effects -------------------------------------------------------
    if "side_effects" not in cfg:
        errors.append("side_effects is missing: list everything the app can do to the outside world (emails, SMS, webhooks, paid APIs, LLM calls, SSH, push, analytics) and how each is contained, or write `side_effects: []` if there are none")
    else:
        for i, se in enumerate(as_list(cfg.get("side_effects"), "side_effects", errors)):
            if not isinstance(se, dict) or not se.get("what") or not se.get("handling"):
                errors.append(f"side_effects[{i}] needs both 'what' and 'handling'")

    # --- scope: full run, or diff-aware (only what changed since base_ref) ----
    scope = as_dict(cfg.get("scope"), "scope", errors) or {"mode": "full"}
    changed_files: list[str] | None = None
    if scope.get("mode", "full") not in ("full", "diff"):
        errors.append("scope.mode must be full or diff")
    elif scope.get("mode") == "diff":
        base = scope.get("base_ref")
        if not base:
            errors.append("scope.mode is diff but scope.base_ref is missing (e.g. origin/main)")
        else:
            committed = git(root, "diff", "--name-only", f"{base}...HEAD")
            if committed is None:
                errors.append(f"scope.base_ref '{base}' not found by git; fetch it or use a branch/commit that exists")
            else:
                uncommitted = git(root, "diff", "--name-only", "HEAD") or ""
                changed_files = sorted({f for f in (committed + "\n" + uncommitted).splitlines() if f.strip()})
                if not changed_files:
                    warnings.append(f"scope is diff but nothing changed since {base}; consider a full run")

    # --- lab machines, never-touch hosts, opt-in simulations -----------------
    lab = as_dict(cfg.get("lab"), "lab", errors)
    never = {str(h).lower() for h in as_list(lab.get("never_touch"), "lab.never_touch", errors)}
    for h in sorted(never & (set(hosts) | set(domains))):
        errors.append(f"'{h}' is in both lab.never_touch and in_scope; remove it from in_scope")
    machines = as_dict(lab.get("machines"), "lab.machines", errors)
    for m, addr in machines.items():
        if str(addr).lower() not in hosts:
            errors.append(f"lab.machines.{m}: address {addr} must also be listed in in_scope.hosts")
        if str(m).lower() in never or str(addr).lower() in never:
            errors.append(f"lab.machines.{m} is also in lab.never_touch")
    snap_cfg = as_dict(lab.get("snapshot"), "lab.snapshot", errors)
    if machines and not (snap_cfg.get("create") and snap_cfg.get("restore")):
        warnings.append("lab.machines are listed but lab.snapshot.create/restore are not: machines can't be snapshotted before changes")
    sim = as_dict(cfg.get("lab_simulation"), "lab_simulation", errors)
    if sim.get("enabled"):
        if prod:
            errors.append("lab_simulation.enabled is not allowed when environment is production")
        if not (snap_cfg.get("create") and snap_cfg.get("restore")):
            errors.append("lab_simulation needs lab.snapshot.create and lab.snapshot.restore (targets are snapshotted first)")
        for i, sc in enumerate(as_list(sim.get("scenarios"), "lab_simulation.scenarios", errors)):
            if not isinstance(sc, dict):
                errors.append(f"lab_simulation.scenarios[{i}] must be a mapping")
                continue
            for key in ("name", "run_on", "targets", "command", "expect"):
                if not sc.get(key):
                    errors.append(f"lab_simulation.scenarios[{i}] needs '{key}'")
            targets = sc.get("targets") or []
            if not isinstance(targets, list):
                errors.append(f"lab_simulation.scenarios[{i}].targets must be a list of machine names")
                targets = []
            for m in [sc.get("run_on")] + targets:
                if m and m not in machines:
                    errors.append(f"lab_simulation.scenarios[{i}]: machine '{m}' is not in lab.machines")
        if not sim.get("scenarios"):
            errors.append("lab_simulation.enabled is true but no scenarios are listed")

    calibration = cfg.get("calibration")
    if calibration is not None and not (isinstance(calibration, dict) and
                                        ("seeded" in calibration or calibration.get("clean_build"))):
        errors.append("calibration must be {seeded: <number of planted bugs>} or {clean_build: true}")

    limits = {**DEFAULT_LIMITS, **as_dict(cfg.get("limits"), "limits", errors)}
    for k, v in limits.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
            errors.append(f"limits.{k} must be a number >= 0; got {v!r}")
    if isinstance(limits.get("parallel_agents"), (int, float)) and limits["parallel_agents"] < 1:
        errors.append("limits.parallel_agents must be at least 1")
    if prod and limits["parallel_agents"] != 1:
        warnings.append("production: parallel_agents forced to 1")
        limits["parallel_agents"] = 1

    # --- requirements, quality gates, observability, platforms -------------------
    requirements = []
    for r in as_list(cfg.get("requirements"), "requirements", errors):
        if not isinstance(r, str) or not r.strip():
            errors.append(f"requirements entries must be paths or URLs; got {r!r}")
            continue
        requirements.append(r)
        if "://" not in r and not (root / r).exists():
            warnings.append(f"requirements: {r} not found; it can't be used as a source of truth")

    gates = dict(DEFAULT_GATES)
    for k, v in as_dict(cfg.get("quality_gates"), "quality_gates", errors).items():
        if k not in DEFAULT_GATES:
            errors.append(f"quality_gates.{k} is not a known gate; known: {sorted(DEFAULT_GATES)}")
        elif k.startswith("max_") and v is not None and (isinstance(v, bool) or not isinstance(v, int) or v < 0):
            errors.append(f"quality_gates.{k} must be a whole number >= 0, or null for no limit; got {v!r}")
        elif k == "min_coverage" and (isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 1):
            errors.append(f"quality_gates.min_coverage must be a share between 0 and 1 (e.g. 0.8); got {v!r}")
        elif k in ("high_risks_tested", "must_tests_run") and not isinstance(v, bool):
            errors.append(f"quality_gates.{k} must be true or false; got {v!r}")
        else:
            gates[k] = v

    observability = as_dict(cfg.get("observability"), "observability", errors)
    for k, v in observability.items():
        if k == "logs":
            if not (isinstance(v, str) or (isinstance(v, list) and all(isinstance(x, str) for x in v))):
                errors.append("observability.logs must be a read-only command, as a string or a list")
        elif k == "error_tracker":
            if not isinstance(v, str):
                errors.append("observability.error_tracker must be a URL or a short description")
        else:
            errors.append(f"observability.{k} is not known; use logs (a read-only command) and/or error_tracker")

    platforms = as_dict(cfg.get("platforms"), "platforms", errors)
    for b in as_list(platforms.get("web_browsers"), "platforms.web_browsers", errors):
        if b not in BROWSERS:
            errors.append(f"platforms.web_browsers: '{b}' is not one of {sorted(BROWSERS)}")
    for key in ("web_viewports", "tui_sizes"):
        for size in as_list(platforms.get(key), f"platforms.{key}", errors):
            if not SIZE_RE.match(str(size)):
                errors.append(f"platforms.{key}: '{size}' must look like 1440x900")

    tools = {t: bool(shutil.which(t)) for t in TOOLS}
    if ttype in ("tui", "cli") and not tools["tmux"]:
        errors.append("tmux is required to drive TUI/CLI apps (apt install tmux / brew install tmux)")

    if errors:
        print(json.dumps({"ok": False, "errors": errors, "warnings": warnings, "env": env_status}, indent=2))
        return 1

    # --- create the run --------------------------------------------------------
    now = dt.datetime.now().astimezone()
    run_id = now.strftime("%Y%m%d-%H%M") + "-" + secrets.token_hex(2)
    run_dir = root / ".qa" / "runs" / run_id
    for sub in ("evidence", "personas", "sessions", "logs", "sandbox"):
        (run_dir / sub).mkdir(parents=True, exist_ok=True)
    (run_dir / "findings.jsonl").touch()
    (run_dir / "logs" / "actions.jsonl").touch()  # every state-changing action, for audit and cleanup
    (run_dir / "coverage.csv").write_text(COVERAGE_HEADER)
    (run_dir / "persona_goals.csv").write_text(PERSONA_HEADER)
    (run_dir / "risks.csv").write_text(RISKS_HEADER + "".join(r + "\n" for r in carried_rows))
    (run_dir / "progress.md").write_text(PROGRESS_TEMPLATE.format(run_id=run_id))
    target_desc = target.get("url") or target.get("base_url") or target.get("app_id") or target.get("app_build") or \
        " ".join(map(str, target.get("command") or [])) or ttype
    if must_test:
        mt_lines = ["Each one gets at least one coverage.csv row with its id in case_ids (references/profile.md §3).", "",
                    "| Case | Area | Title | Blocker | Roles |", "|---|---|---|---|---|"]
        mt_lines += [f"| {c['id']} | {c['area']} | {c['title']} | {'yes' if c.get('release_blocker') else ''} | "
                     f"{', '.join(c.get('roles') or [])} |" for c in must_test]
    else:
        mt_lines = ["- none" + (" apply to this run" if profile else " (no .qa/profile.yaml)")]
    mt_lines += [f"- Skipped {s['id']}: {s['reason']}" for s in must_test_skipped]
    (run_dir / "test-plan.md").write_text(TEST_PLAN_TEMPLATE.format(
        run_id=run_id, target=f"{ttype} {target_desc}", environment=env_name, depth=depth, max_hours=limits["max_hours"],
        must_test="\n".join(mt_lines),
        gates="\n".join(f"- {k}: {'no limit' if v is None else str(v).lower() if isinstance(v, bool) else v}"
                       for k, v in gates.items())))

    version = None
    if target.get("version_command"):
        vcmd = target["version_command"]
        # Accept a list (preferred) or a plain string, which is split like a shell would, without running a shell.
        vcmd = shlex.split(vcmd) if isinstance(vcmd, str) else [str(c) for c in vcmd]
        try:
            out = subprocess.run(vcmd, capture_output=True, text=True, timeout=15, cwd=root)
            version = (out.stdout or out.stderr).strip().splitlines()[0][:200] if (out.stdout or out.stderr) else None
        except (OSError, ValueError, subprocess.TimeoutExpired, IndexError):
            warnings.append("target.version_command failed; app version not recorded")

    gitignore_updated = False
    if git(root, "rev-parse", "--is-inside-work-tree") == "true":
        gi = root / ".gitignore"
        existing = gi.read_text() if gi.exists() else ""
        needed = [line for line in (".qa/runs/", ".qa/*.env", ".qa/credentials*") if line not in existing.splitlines()]
        if needed:
            with gi.open("a") as fh:
                fh.write(("\n" if existing and not existing.endswith("\n") else "") + "# independent-qa output and secrets\n" + "\n".join(needed) + "\n")
            gitignore_updated = True

    run_info = {
        "run_id": run_id,
        "started": now.isoformat(timespec="seconds"),
        "target": {k: v for k, v in target.items()},
        "environment": env_name,
        "production_mode": prod,
        "depth": depth,
        "git": {"sha": git(root, "rev-parse", "HEAD"), "branch": git(root, "rev-parse", "--abbrev-ref", "HEAD"),
                "dirty": bool(git(root, "status", "--porcelain"))},
        "app_version": version,
        "config_sha256": hashlib.sha256(raw.encode()).hexdigest()[:16],
        "allowed_actions": actions,
        "limits": limits,
        "tools": tools,
        "env": env_status,
        "scope": {"mode": scope.get("mode", "full"), "base_ref": scope.get("base_ref"),
                  "changed_files": changed_files[:1000] if changed_files is not None else None},
        "calibration": calibration,  # a human adds "found" after comparing with the seeded list
        "lab": {"machines": sorted(machines), "never_touch": sorted(never),
                "simulation_enabled": bool(sim.get("enabled"))},
        "independence": None,  # set during the run: "full" | "partial" | "none" (see SKILL.md)
        "smoke": None,  # set in Phase 0b: {"passed": true|false, "notes": "..."} (references/test-strategy.md §1)
        "quality_gates": gates,
        "requirements": requirements,
        "observability": observability or None,
        "profile": {"path": str(profile_path.relative_to(root)) if profile_path.is_relative_to(root) else str(profile_path),
                    "sha256": hashlib.sha256(profile_raw.encode()).hexdigest()[:16],
                    "kinds": (profile.get("app") or {}).get("kinds") or []} if profile else None,
        "must_test": must_test,  # the profile's cases for this run; summarize.py requires each in coverage.csv
        "must_test_skipped": must_test_skipped,
        "carried_risks": len(carried_rows),  # rows copied from .qa/risks.csv into risks.csv
        "app_map": ".qa/app-map.md" if app_map.exists() else None,  # read it after Phase 1, never before
    }
    (run_dir / "run.json").write_text(json.dumps(run_info, indent=2))

    print(json.dumps({"ok": True, "run_dir": str(run_dir), "run_id": run_id, "production_mode": prod,
                      "scope": scope.get("mode", "full"),
                      "changed_files": len(changed_files) if changed_files is not None else None,
                      "allowed_actions": actions, "limits": limits, "quality_gates": gates, "env": env_status, "tools": tools,
                      "profile": bool(profile), "must_test": [c["id"] for c in must_test],
                      "must_test_skipped": must_test_skipped, "carried_risks": len(carried_rows),
                      "app_map": run_info["app_map"],
                      "gitignore_updated": gitignore_updated, "warnings": warnings}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
