#!/usr/bin/env python3
"""Validate a QA run's findings and coverage, then compute the summary and score.

Usage:
  summarize.py RUN_DIR [--previous PREVIOUS_RUN_DIR]

Reads RUN_DIR/findings.jsonl, coverage.csv, persona_goals.csv and run.json.
If anything is invalid (a confirmed finding with no evidence file, an
unverified finding, a failed check that points at no finding...), it prints
every problem and exits 1 without writing a summary. Fix them and run it again.
On success it writes RUN_DIR/summary.md (paste it into the report) and
RUN_DIR/docs-issues.md (every confirmed `kind: docs` finding), and exits 0.

The score uses only confirmed and intermittent findings. Simulated persona
results are reported separately and never change the score.

With --previous, findings are matched to the earlier run by `fingerprint`
(falling back to the title) and listed as new / still present / not reported
this run, so nightly runs don't re-announce known bugs as new.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path

SEVERITIES = ["critical", "high", "medium", "low"]
STATUSES = {"confirmed", "intermittent", "not_reproduced", "unverified"}
KINDS = {"functional", "ux", "accessibility", "security", "performance", "content", "data", "crash", "visual", "docs"}
SOURCES = {"persona", "coverage", "edge", "code", "destructive"}
COVERAGE_RESULTS = {"pass", "fail", "na", "not_tested"}
PERSONA_RESULTS = {"success", "fail", "gave_up"}
INTRODUCED = {"new", "pre_existing", "unknown"}
DISPOSITIONS = {"fixed", "wrong", "intentional", "didnt_matter", "open"}
MIN_VERIFIERS_SERIOUS = 2  # critical/high must be reproduced by two independent verifiers
SECURITY_MIN_CONFIDENCE = 0.8  # security findings below this are "needs review", not counted

# Score rubric: start at 100 and subtract per counted finding.
DEDUCTION = {"critical": 25, "high": 10, "medium": 3, "low": 1}
LOW_CAP = 10              # low-severity findings can cost at most 10 points in total
COVERAGE_TARGET = 0.70    # below 70% of applicable checks tested -> extra deduction
COVERAGE_PENALTY = 10
ID_RE = re.compile(r"^QA-\d{3,}$")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run_dir")
    ap.add_argument("--previous", help="an earlier run directory to compare with")
    ap.add_argument("--top", type=int, default=10, help="how many findings to list under 'Fix first' (default 10)")
    a = ap.parse_args()
    run = Path(a.run_dir)
    if not run.is_dir():
        print(f"summarize.py: {run} is not a directory")
        return 1
    if a.previous and not (Path(a.previous) / "findings.jsonl").exists():
        print(f"summarize.py: --previous {a.previous} has no findings.jsonl")
        return 1
    errors: list[str] = []
    run_root = run.resolve()

    run_info = {}
    if (run / "run.json").exists():
        try:
            run_info = json.loads((run / "run.json").read_text())
        except json.JSONDecodeError as e:
            errors.append(f"run.json is not valid JSON ({e})")
        if not isinstance(run_info, dict):
            errors.append("run.json must contain a JSON object")
            run_info = {}
    else:
        errors.append("run.json missing: was preflight.py run for this directory?")

    # --- findings ---------------------------------------------------------------
    findings = []
    fpath = run / "findings.jsonl"
    if not fpath.exists():
        errors.append("findings.jsonl missing")
    else:
        for n, line in enumerate(fpath.read_text().splitlines(), 1):
            if not line.strip():
                continue
            try:
                f = json.loads(line)
            except json.JSONDecodeError as e:
                errors.append(f"findings.jsonl line {n}: not valid JSON ({e})")
                continue
            if not isinstance(f, dict):
                errors.append(f"findings.jsonl line {n}: each line must be a JSON object")
                continue
            fid = f.get("id", f"line {n}")
            if not ID_RE.match(str(f.get("id", ""))):
                errors.append(f"{fid}: id must look like QA-001")
            for key in ("title", "where", "expected", "actual"):
                if not str(f.get(key, "")).strip():
                    errors.append(f"{fid}: '{key}' is empty")
            if f.get("severity") not in SEVERITIES:
                errors.append(f"{fid}: severity must be one of {SEVERITIES}")
            if f.get("status") not in STATUSES:
                errors.append(f"{fid}: status must be one of {sorted(STATUSES)}")
            if f.get("kind") not in KINDS:
                errors.append(f"{fid}: kind must be one of {sorted(KINDS)}")
            if f.get("source") not in SOURCES:
                errors.append(f"{fid}: source must be one of {sorted(SOURCES)}")
            if f.get("status") == "unverified":
                errors.append(f"{fid}: still 'unverified'. Run the verification pass and set confirmed / intermittent / not_reproduced")
            if f.get("status") in ("confirmed", "intermittent"):
                steps = f.get("steps") or []
                if not isinstance(steps, list) or not steps or not all(isinstance(x, str) and x.strip() for x in steps):
                    errors.append(f"{fid}: confirmed/intermittent findings need a non-empty 'steps' list of strings")
                ev = f.get("evidence") or []
                if isinstance(ev, str):
                    ev = [ev]
                if not isinstance(ev, list) or not ev:
                    errors.append(f"{fid}: confirmed/intermittent findings need at least one evidence file")
                    ev = []
                for e in ev:
                    path = (run / str(e)).resolve()
                    if path != run_root and run_root not in path.parents:
                        errors.append(f"{fid}: evidence must be inside the run directory (got {e}); copy it into evidence/")
                    elif not path.is_file():
                        errors.append(f"{fid}: evidence file not found: {e} (paths are relative to the run directory)")
                m = re.match(r"^(\d+)/(\d+)$", str(f.get("repro", "")))
                if not m:
                    errors.append(f"{fid}: 'repro' must record attempts like '2/2' or '1/3'")
                elif not 0 < int(m.group(1)) <= int(m.group(2)):
                    errors.append(f"{fid}: 'repro' {f.get('repro')} must have between 1 and all attempts reproducing it")
                verifiers = f.get("verifiers", 0) or 0
                if isinstance(verifiers, bool) or not isinstance(verifiers, int) or verifiers < 0:
                    errors.append(f"{fid}: 'verifiers' must be a whole number")
                    verifiers = 0
                if f.get("status") == "confirmed" and f.get("severity") in ("critical", "high"):
                    if verifiers < MIN_VERIFIERS_SERIOUS:
                        errors.append(f"{fid}: {f.get('severity')} findings need 'verifiers' >= {MIN_VERIFIERS_SERIOUS} "
                                      "(two independent verifiers reproduced it); otherwise lower to intermittent or re-verify")
            if f.get("kind") == "security":
                try:
                    if isinstance(f.get("confidence"), bool):
                        raise TypeError
                    conf = float(f.get("confidence"))
                    if not 0 <= conf <= 1:
                        raise ValueError
                except (TypeError, ValueError):
                    errors.append(f"{fid}: security findings need 'confidence' between 0 and 1 (see references/security.md)")
            if f.get("introduced", "unknown") not in INTRODUCED:
                errors.append(f"{fid}: introduced must be one of {sorted(INTRODUCED)}")
            if f.get("disposition") is not None and f.get("disposition") not in DISPOSITIONS:
                errors.append(f"{fid}: disposition must be one of {sorted(DISPOSITIONS)} (filled in by a human after review)")
            findings.append(f)
        ids = [f.get("id") for f in findings]
        for dup in [i for i, c in Counter(ids).items() if c > 1]:
            errors.append(f"{dup}: id used more than once")
    known_ids = {f.get("id") for f in findings}
    status_of = {f.get("id"): f.get("status") for f in findings}

    # --- coverage -------------------------------------------------------------
    coverage = []
    cpath = run / "coverage.csv"
    if not cpath.exists():
        errors.append("coverage.csv missing")
    else:
        with cpath.open(newline="") as fh:
            for n, row in enumerate(csv.DictReader(fh), 2):
                res = (row.get("result") or "").strip()
                if res not in COVERAGE_RESULTS:
                    errors.append(f"coverage.csv line {n}: result must be one of {sorted(COVERAGE_RESULTS)}")
                    continue
                ids = [i.strip() for i in (row.get("finding_ids") or "").replace(";", " ").split() if i.strip()]
                if res == "fail" and not ids:
                    errors.append(f"coverage.csv line {n}: a 'fail' must list its finding id(s)")
                for i in ids:
                    if i not in known_ids:
                        errors.append(f"coverage.csv line {n}: finding {i} is not in findings.jsonl")
                if res == "fail" and ids and all(status_of.get(i) == "not_reproduced" for i in ids):
                    errors.append(f"coverage.csv line {n}: 'fail' rests only on not_reproduced findings; "
                                  "re-check it and record pass, or not_tested with the reason")
                if res == "not_tested" and not (row.get("note") or "").strip():
                    errors.append(f"coverage.csv line {n}: 'not_tested' needs a reason in note")
                coverage.append(row)
        if not coverage:
            errors.append("coverage.csv has no rows: record what was and was not tested")

    # --- personas ----------------------------------------------------------------
    goals = []
    gpath = run / "persona_goals.csv"
    if gpath.exists():
        with gpath.open(newline="") as fh:
            for n, row in enumerate(csv.DictReader(fh), 2):
                if (row.get("result") or "").strip() not in PERSONA_RESULTS:
                    errors.append(f"persona_goals.csv line {n}: result must be one of {sorted(PERSONA_RESULTS)}")
                    continue
                for col in ("steps", "dead_ends", "backtracks"):
                    if not str(row.get(col, "")).strip().isdigit():
                        errors.append(f"persona_goals.csv line {n}: {col} must be a whole number")
                goals.append(row)

    independence = run_info.get("independence")
    if independence not in ("full", "partial", "none"):
        errors.append("run.json 'independence' must be set to full, partial or none (see SKILL.md, Phase 1)")

    if errors:
        print("summarize.py: fix these and run again:\n- " + "\n- ".join(errors))
        return 1

    # --- compute -------------------------------------------------------------------
    def low_conf_security(f: dict) -> bool:
        return f.get("kind") == "security" and float(f.get("confidence", 1)) < SECURITY_MIN_CONFIDENCE
    counted = [f for f in findings if f["status"] in ("confirmed", "intermittent") and not low_conf_security(f)]
    needs_review = [f for f in findings if f["status"] in ("confirmed", "intermittent") and low_conf_security(f)]
    by_sev = Counter(f["severity"] for f in counted)
    lines = []
    score = 100
    for sev in SEVERITIES:
        n = by_sev.get(sev, 0)
        cost = n * DEDUCTION[sev]
        if sev == "low":
            cost = min(cost, LOW_CAP)
        if n:
            lines.append(f"- {n} × {sev} = −{cost}" + (" (capped)" if sev == "low" and n * DEDUCTION[sev] > LOW_CAP else ""))
        score -= cost
    applicable = [r for r in coverage if r["result"] != "na"]
    tested = [r for r in applicable if r["result"] in ("pass", "fail")]
    cov = len(tested) / len(applicable) if applicable else 0.0
    if cov < COVERAGE_TARGET:
        lines.append(f"- coverage {cov:.0%} is below {COVERAGE_TARGET:.0%} = −{COVERAGE_PENALTY}")
        score -= COVERAGE_PENALTY
    score = max(score, 0)

    out = ["## Summary (generated by summarize.py)", "",
           f"**Health score: {score}/100**, from confirmed and intermittent findings only. "
           f"Not comparable across different depths or targets.", "",
           "Score arithmetic: start at 100", *(lines or ["- no deductions"]), f"- = {score}", "",
           "| Severity | Confirmed | Intermittent | Not reproduced |", "|---|---|---|---|"]
    for sev in SEVERITIES:
        c = Counter(f["status"] for f in findings if f["severity"] == sev and f not in needs_review)
        out.append(f"| {sev} | {c.get('confirmed', 0)} | {c.get('intermittent', 0)} | {c.get('not_reproduced', 0)} |")
    out += ["", f"**Coverage:** {len(tested)} of {len(applicable)} applicable checks tested ({cov:.0%}); "
                f"{sum(1 for r in coverage if r['result'] == 'na')} not applicable.", "",
            f"**Independence of the new-user pass:** {independence}", ""]
    not_tested = [r for r in coverage if r["result"] == "not_tested"]
    out.append("### Not tested")
    out += [f"- {r['area']} / {r['check']}: {r['note']}" for r in not_tested] or ["- (everything applicable was tested)"]
    if goals:
        total = len(goals)
        ok = sum(1 for g in goals if g["result"] == "success")
        dead = sum(int(g["dead_ends"]) for g in goals)
        out += ["", "### New-user scorecard (simulated personas, not counted in the score)",
                f"- Goals completed: {ok}/{total} ({ok / total:.0%})",
                f"- Dead ends hit: {dead}",
                "", "| Persona | Goal | Result | Steps | Dead ends | Steps to first value |", "|---|---|---|---|---|---|"]
        out += [f"| {g['persona']} | {g['goal']} | {g['result']} | {g['steps']} | {g['dead_ends']} | {g.get('steps_to_first_value', '')} |" for g in goals]
    if needs_review:
        out += ["", f"### Security notes, needs review (confidence below {SECURITY_MIN_CONFIDENCE}; not counted)"]
        out += [f"- {f['id']}: {f['title']} (confidence {f.get('confidence')})" for f in needs_review]
    actions_log = run / "logs" / "actions.jsonl"
    if actions_log.exists():
        n_actions = sum(1 for line in actions_log.read_text().splitlines() if line.strip())
        out += ["", f"**State-changing actions logged:** {n_actions} (logs/actions.jsonl)"]
    else:
        out += ["", "**State-changing actions logged:** none recorded (logs/actions.jsonl missing)"]
    sev_rank = {s: i for i, s in enumerate(SEVERITIES)}
    first = sorted(counted, key=lambda f: (sev_rank[f["severity"]], f["status"] != "confirmed",
                                           f.get("introduced") == "pre_existing", f["id"]))[:a.top]
    if first:
        out += ["", f"### Fix first (top {len(first)})"]
        out += [f"{i}. **{f['id']}** [{f['severity']}] {f['title']} ({f['where']})" for i, f in enumerate(first, 1)]
    spend = run_info.get("spend") or {}
    if spend:
        cap = spend.get("cap_usd")
        out += ["", f"**Model / API spend:** ${float(spend.get('used_usd', 0)):.2f}" + (f" of a ${float(cap):.2f} cap" if cap else "")
                + (f" ({spend['source']})" if spend.get("source") else "")]
    docs = [f for f in findings if f.get("kind") == "docs" and f["status"] in ("confirmed", "intermittent")]
    docs_lines = ["# Documentation issues", "",
                  f"Generated by summarize.py from {len(docs)} confirmed `kind: docs` finding(s). "
                  "Each says which document, what it claims, and what actually happened.", ""]
    for f in sorted(docs, key=lambda f: (sev_rank[f["severity"]], f["id"])):
        docs_lines += [f"## {f['id']}: {f['title']}", f"- Where: {f['where']}", f"- Severity: {f['severity']}",
                       f"- The docs say / expected: {f['expected']}", f"- What happened: {f['actual']}",
                       "- Steps: " + "; ".join(str(x) for x in f.get("steps") or []), ""]
    (run / "docs-issues.md").write_text("\n".join(docs_lines) + "\n")
    intro = Counter(f.get("introduced", "unknown") for f in counted)
    if intro.get("pre_existing"):
        out += ["", f"**Pre-existing:** {intro['pre_existing']} of the counted findings already existed before the "
                     "change under test (also present on the base build or in an earlier run), so they are not this change's fault."]
    classes: dict[str, list[str]] = {}
    for f in counted:
        if f.get("class"):
            classes.setdefault(f["class"], []).append(f["id"])
    if classes:
        out += ["", "### Bug classes (fix the pattern, not just the instance)"]
        out += [f"- {c}: {', '.join(ids)}" for c, ids in sorted(classes.items())]
    if a.previous:
        prev_path = Path(a.previous) / "findings.jsonl"

        def key(f: dict) -> str:
            return str(f.get("fingerprint") or f.get("title", "")).strip().lower()
        prev_rows = []
        for line in prev_path.read_text().splitlines():
            try:
                row = json.loads(line) if line.strip() else None
            except json.JSONDecodeError:
                row = None
            if isinstance(row, dict):
                prev_rows.append(row)
        prev = {key(f): f for f in prev_rows if f.get("status") in ("confirmed", "intermittent")}
        now = {key(f): f for f in counted}
        new = [now[k]["id"] for k in now if k not in prev]
        same = [f"{now[k]['id']} (was {prev[k].get('id')})" for k in now if k in prev]
        gone = [f"{prev[k].get('id')}: {prev[k].get('title')}" for k in prev if k not in now]
        out += ["", f"### Compared with previous run ({Path(a.previous).name})",
                f"- New this run: {', '.join(new) or 'none'}",
                f"- Still present: {', '.join(same) or 'none'}",
                "- Not reported this run (fixed, or not re-tested: check coverage before calling it fixed):"]
        out += [f"  - {g}" for g in gone] or ["  - none"]
    (run / "summary.md").write_text("\n".join(out) + "\n")
    print(f"summary written to {run / 'summary.md'}: score {score}/100, coverage {cov:.0%}, "
          f"{len(counted)} counted findings, {len(not_tested)} checks not tested")
    return 0


if __name__ == "__main__":
    sys.exit(main())
