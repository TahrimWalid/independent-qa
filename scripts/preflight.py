#!/usr/bin/env python3
"""Validate the QA config, check safety rules, and create the run directory.

Usage:
  preflight.py [--config .qa/config.yaml] [--root .]

On success, prints a JSON summary including "run_dir" and exits 0.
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
import secrets
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

TARGET_TYPES = {"web", "ios", "android", "tui", "cli"}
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
TOOLS = ["tmux", "node", "npx", "playwright", "agent-browser", "maestro", "adb", "xcrun", "git", "python3"]

COVERAGE_HEADER = "area,check,result,finding_ids,note\n"
PERSONA_HEADER = "persona,goal,result,steps,dead_ends,backtracks,steps_to_first_value,notes\n"
PROGRESS_TEMPLATE = """# Progress: {run_id}

Tick each phase when it is finished. If the run stops, resume from the first unticked phase.

- [x] 0. Preflight (preflight.py passed)
- [ ] 1. Cold-start persona pass (code-blind)
- [ ] 2. Inventory + coverage pass
- [ ] 3. Edge cases + destructive block (throwaway accounts only, last)
- [ ] 4. Code-level pass incl. security review (report-only)
- [ ] 4b. Ship test (build, check, install, run the package)
- [ ] 5. Verification pass (independent)
- [ ] 6. Regression tests
- [ ] 7. Secret scan (secret_scan.py --fix exits 0)
- [ ] 8. Report (summarize.py passes, report.md written)
- [ ] 9. Cleanup (created data removed or listed)

## Notes / where I stopped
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


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=".qa/config.yaml")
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

    if ttype == "web":
        url = target.get("url")
        host = urlparse(url).hostname if isinstance(url, str) else None
        if not url or not isinstance(url, str) or urlparse(url).scheme not in ("http", "https") or not host:
            errors.append("target.url must be a full http(s) URL for a web target")
        elif host.lower() not in domains:
            errors.append(f"target.url host '{host}' is not listed in in_scope.domains; add it (and any auth/API domains the login uses)")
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
        if ttype in ("web", "ios", "android"):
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
                if not is_set and key in ("password_env", "email_env", "username_env"):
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
    for sub in ("evidence", "personas", "logs", "sandbox"):
        (run_dir / sub).mkdir(parents=True, exist_ok=True)
    (run_dir / "findings.jsonl").touch()
    (run_dir / "logs" / "actions.jsonl").touch()  # every state-changing action, for audit and cleanup
    (run_dir / "coverage.csv").write_text(COVERAGE_HEADER)
    (run_dir / "persona_goals.csv").write_text(PERSONA_HEADER)
    (run_dir / "progress.md").write_text(PROGRESS_TEMPLATE.format(run_id=run_id))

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
    }
    (run_dir / "run.json").write_text(json.dumps(run_info, indent=2))

    print(json.dumps({"ok": True, "run_dir": str(run_dir), "run_id": run_id, "production_mode": prod,
                      "scope": scope.get("mode", "full"),
                      "changed_files": len(changed_files) if changed_files is not None else None,
                      "allowed_actions": actions, "limits": limits, "env": env_status, "tools": tools,
                      "gitignore_updated": gitignore_updated, "warnings": warnings}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
