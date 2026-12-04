#!/usr/bin/env python3
"""Measure how far this QA process can be trusted, across all runs.

Usage:
  trust_report.py [--qa-dir .qa]

Reads every .qa/runs/*/ (run.json, findings.jsonl, summary.md) plus the
optional .qa/escaped.jsonl, and prints a markdown report:

  - per run: date, commit, depth, release recommendation (gate), score,
    coverage, counted findings
  - precision: of the findings humans have reviewed (the `disposition` field:
    fixed | wrong | intentional | didnt_matter), how many were real and worth fixing
  - calibration: catch rate on seeded-bug runs, false alarms on known-clean runs
    (run.json "calibration": {"seeded": N, "found": M} or {"clean_build": true})
  - escapes: bugs users found that QA missed (.qa/escaped.jsonl, one JSON per
    line: {"date", "title", "where", "missed_because"}). Turn each escape into an
    eval case so the skill is measured against it from then on.

Precision without recall is meaningless and vice versa; this report shows both.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

SECURITY_MIN_CONFIDENCE = 0.8  # keep in step with summarize.py: lower-confidence security notes are not counted


def counted_finding(f: dict) -> bool:
    """The same rule summarize.py uses for the score: confirmed/intermittent, minus low-confidence security notes."""
    if f.get("status") not in ("confirmed", "intermittent"):
        return False
    if f.get("kind") == "security":
        try:
            return float(f.get("confidence", 1)) >= SECURITY_MIN_CONFIDENCE
        except (TypeError, ValueError):
            return False
    return True


def load_jsonl(p: Path) -> list[dict]:
    if not p.exists():
        return []
    out = []
    for line in p.read_text().splitlines():
        if line.strip():
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(row, dict):
                out.append(row)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--qa-dir", default=".qa")
    a = ap.parse_args()
    qa = Path(a.qa_dir)
    runs = sorted(p for p in (qa / "runs").glob("*") if (p / "run.json").exists())
    if not runs:
        print(f"trust_report.py: no runs found under {qa / 'runs'}")
        return 1

    lines = ["# QA trust report", "",
             "| Run | Commit | Depth | Gate | Score | Coverage | Counted findings | Calibration |",
             "|---|---|---|---|---|---|---|---|"]
    dispositions: Counter = Counter()
    seeded = found = 0
    clean_runs = clean_false_alarms = 0
    skipped = []
    for r in runs:
        try:
            info = json.loads((r / "run.json").read_text())
        except json.JSONDecodeError:
            skipped.append(r.name)
            continue
        findings = load_jsonl(r / "findings.jsonl")
        counted = [f for f in findings if counted_finding(f)]
        for f in counted:
            if f.get("disposition") and f["disposition"] != "open":
                dispositions[f["disposition"]] += 1
        summary = (r / "summary.md").read_text() if (r / "summary.md").exists() else ""
        score = re.search(r"Health score: (\d+)/100", summary)
        gate = re.search(r"Release recommendation: \*\*([A-Z-]+)\*\*", summary)
        cov = re.search(r"tested \((\d+)%\)", summary)
        cal = info.get("calibration") or {}
        cal_text = ""
        if "seeded" in cal:
            seeded += int(cal["seeded"] or 0)
            found += int(cal.get("found") or 0)
            cal_text = f"seeded {cal.get('found', 0)}/{cal['seeded']} caught"
        elif cal.get("clean_build"):
            clean_runs += 1
            clean_false_alarms += len(counted)
            cal_text = f"clean build: {len(counted)} false alarm(s)"
        sha = (info.get("git") or {}).get("sha") or "?"
        lines.append(f"| {r.name} | {sha[:8]} | {info.get('depth', '?')} | {gate.group(1) if gate else '–'} | "
                     f"{score.group(1) if score else '–'} | {cov.group(1) + '%' if cov else '–'} | {len(counted)} | {cal_text} |")

    if skipped:
        lines += ["", f"Skipped (run.json is not valid JSON): {', '.join(skipped)}"]
    reviewed = sum(dispositions.values())
    lines += ["", "## Precision (from human dispositions)"]
    if reviewed:
        real = dispositions.get("fixed", 0)
        lines += [f"- Reviewed findings: {reviewed}",
                  f"- Fixed (real and worth fixing): {real} ({real / reviewed:.0%})",
                  f"- Wrong (not a bug): {dispositions.get('wrong', 0)}",
                  f"- Intentional (works as designed): {dispositions.get('intentional', 0)}",
                  f"- Didn't matter: {dispositions.get('didnt_matter', 0)}"]
    else:
        lines.append("- No dispositions yet. After reviewing a report, set each finding's `disposition` "
                     "(fixed / wrong / intentional / didnt_matter) in findings.jsonl.")

    lines += ["", "## Calibration"]
    lines.append(f"- Seeded-bug catch rate: {found}/{seeded} ({found / seeded:.0%})" if seeded
                 else "- No seeded-bug runs yet (see SKILL.md, Calibration).")
    lines.append(f"- Known-clean builds: {clean_runs} run(s), {clean_false_alarms} counted finding(s) "
                 "(each is either a false alarm or a real bug nobody knew about; review them)" if clean_runs
                 else "- No known-clean runs yet.")

    escapes = load_jsonl(qa / "escaped.jsonl")
    lines += ["", "## Escaped bugs (found by users, missed by QA)"]
    if escapes:
        lines += [f"- {e.get('date', '?')}: {e.get('title', '?')} ({e.get('where', '?')}); "
                  f"missed because: {e.get('missed_because', 'unknown')}" for e in escapes]
        lines.append("- Each escape should become an eval case under the skill's evals/ folder.")
    else:
        lines.append("- None recorded. Add them to .qa/escaped.jsonl when users report bugs QA should have caught.")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
