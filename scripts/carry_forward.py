#!/usr/bin/env python3
"""Keep what a run learned about this app for the next run, and draft changes to the app profile.

Usage:
  carry_forward.py RUN_DIR [--root .] [--profile .qa/profile.yaml]

Run it after summarize.py has passed (it needs RUN_DIR/summary.md). It:
  - copies RUN_DIR/risks.csv to .qa/risks.csv. preflight.py seeds the next
    run's risks.csv from it, so the risk analysis grows across runs instead of
    starting from nothing. A run with no risks (e.g. BLOCKED) keeps the old file.
  - copies RUN_DIR/inventory.md to .qa/app-map.md: the screens, routes,
    endpoints, commands, roles and states found so far. The next run reads it
    after the persona pass, never before.
  - writes RUN_DIR/profile-suggestions.md: a must-test case for every counted
    critical or high finding that no must-test case covered, ready to paste into
    .qa/profile.yaml, or a starter profile if there is none. It never edits the
    profile itself: a person decides what the app must be tested for.

Both .qa files are meant to be committed and reviewed like code. Run the secret
scan over them afterwards (SKILL.md, Phase 8). Prints a JSON summary; exits 1
if the run isn't summarized yet.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
from pathlib import Path

RISKS_HEADER = "id,area,risk,likelihood,impact,note"
SERIOUS = ("critical", "high")


def yaml_str(text: str) -> str:
    """A one-line double-quoted YAML string."""
    return json.dumps(" ".join(str(text).split()), ensure_ascii=False)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run_dir")
    ap.add_argument("--root", default=".", help="project root (where .qa/ lives)")
    ap.add_argument("--profile", default=".qa/profile.yaml")
    a = ap.parse_args()
    run, root = Path(a.run_dir), Path(a.root).resolve()
    if not (run / "run.json").is_file():
        print(f"carry_forward.py: {run} has no run.json; is it a run directory?")
        return 1
    if not (run / "summary.md").is_file():
        print("carry_forward.py: run summarize.py until it passes first, so only a validated run is carried forward")
        return 1
    try:
        info = json.loads((run / "run.json").read_text())
    except json.JSONDecodeError as e:
        print(f"carry_forward.py: run.json is not valid JSON ({e})")
        return 1
    qa = root / ".qa"
    qa.mkdir(exist_ok=True)
    result: dict = {"ok": True, "run_id": info.get("run_id")}

    # --- risks --------------------------------------------------------------------
    rpath = run / "risks.csv"
    lines = rpath.read_text().splitlines() if rpath.exists() else []
    rows = [line for line in lines[1:] if line.strip()]
    if lines and lines[0].strip() == RISKS_HEADER and rows:
        (qa / "risks.csv").write_text(RISKS_HEADER + "\n" + "\n".join(rows) + "\n")
        result["risks"] = f"{len(rows)} risk(s) written to .qa/risks.csv"
    else:
        result["risks"] = "risks.csv empty or missing: .qa/risks.csv left as it was"

    # --- app map ------------------------------------------------------------------
    inv = run / "inventory.md"
    if inv.is_file() and inv.read_text().strip():
        (qa / "app-map.md").write_text(
            f"<!-- Carried forward by carry_forward.py from run {info.get('run_id')} "
            f"(git {str((info.get('git') or {}).get('sha') or '')[:12]}). Edit freely; the next run starts from it "
            "after the persona pass and updates it. -->\n\n" + inv.read_text())
        result["app_map"] = "inventory.md written to .qa/app-map.md"
    else:
        result["app_map"] = "no inventory.md in the run: .qa/app-map.md left as it was"

    # --- profile suggestions ----------------------------------------------------------
    findings = []
    fpath = run / "findings.jsonl"
    for line in (fpath.read_text().splitlines() if fpath.exists() else []):
        try:
            f = json.loads(line) if line.strip() else None
        except json.JSONDecodeError:
            f = None
        if isinstance(f, dict):
            findings.append(f)
    covered: set[str] = set()
    cpath = run / "coverage.csv"
    if cpath.exists():
        for row in csv.DictReader(io.StringIO(cpath.read_text())):
            if (row.get("case_ids") or "").strip():
                covered |= set(re.split(r"[\s,;]+", row.get("finding_ids") or "")) - {""}
    serious = [f for f in findings if f.get("status") in ("confirmed", "intermittent") and f.get("severity") in SERIOUS
               and not (f.get("kind") == "security" and float(f.get("confidence", 1) or 0) < 0.8)
               and f.get("id") not in covered]

    profile_path = root / a.profile if not Path(a.profile).is_absolute() else Path(a.profile)
    used = [int(m) for m in re.findall(r"\bid:\s*[\"']?MT(\d+)", profile_path.read_text())] if profile_path.exists() else []
    next_id = max(used, default=0) + 1
    out = [f"# Suggested changes to {a.profile} (from run {info.get('run_id')})", "",
           "Nothing here has changed the profile. Review it, and copy what this app should be tested for on every "
           "run into the profile. Delete this file once done.", ""]
    if not profile_path.exists():
        out += ["## A starter profile", "",
                "This project has no app profile yet. Fill in what you know; references/profile.md explains each field.",
                "", "```yaml", "app:", "  summary: \"<what the app is for, in one sentence>\"",
                "  kinds: []            # see references/app-kinds.md", "  users: []", "  core_journeys: []",
                "must_test: []", "fragile_areas: []", "test_data: []", "```", ""]
    if serious:
        out += ["## Must-test cases from this run's serious findings", "",
                "Each one keeps a critical or high bug from coming back unnoticed. Keep release_blocker for the ones "
                "that should stop a release whatever their severity next time.", "", "```yaml", "must_test:"]
        for f in serious:
            steps = [s for s in (f.get("steps") or []) if isinstance(s, str)]
            out += [f"  - id: MT{next_id}", f"    title: {yaml_str('Regression: ' + str(f.get('title', '')))}",
                    f"    area: {yaml_str(f.get('where') or 'unknown')}", "    steps:"]
            out += [f"      - {yaml_str(s)}" for s in steps] or ["      - \"<steps>\""]
            out += [f"    expect: {yaml_str(f.get('expected') or '<what should happen>')}",
                    f"    release_blocker: {'true' if f.get('severity') == 'critical' else 'false'}",
                    "    note: " + yaml_str(f"From {f.get('id')} in run {info.get('run_id')}")]
            next_id += 1
        out += ["```", ""]
    out += ["## Fragile areas, test data and journeys learned this run", "",
            "<!-- The agent adds these: areas where bugs clustered, data that exposed problems, and core journeys the "
            "profile doesn't list yet. -->", ""]
    (run / "profile-suggestions.md").write_text("\n".join(out))
    result["suggested_cases"] = len(serious)
    result["suggestions"] = str(run / "profile-suggestions.md")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
