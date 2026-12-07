#!/usr/bin/env python3
"""Validate a QA run, then compute the summary, the score and the release recommendation.

Usage:
  summarize.py RUN_DIR [--previous PREVIOUS_RUN_DIR] [--top N]

Reads RUN_DIR/run.json, findings.jsonl, coverage.csv, risks.csv and
persona_goals.csv. If anything is invalid (a confirmed finding with no evidence
file or no oracle, an unverified finding, a failed check that points at no
finding, a risk that no check is linked to, no smoke-test result...), it prints
every problem and exits 1 without writing a summary. Fix them and run it again.
On success it writes RUN_DIR/summary.md (paste it into the report unchanged)
and RUN_DIR/docs-issues.md (every confirmed `kind: docs` finding), and exits 0.

The summary opens with the release recommendation, worked out from the
quality gates in run.json (references/test-strategy.md §6):
  BLOCKED       the smoke test failed, so the build could not be tested
  NO-GO         counted findings exceed a max_* gate
  NO-GO         also: a must-test case marked release_blocker failed
  INCONCLUSIVE  no finding gate exceeded, but too little was tested to recommend
                shipping (coverage below min_coverage, a high risk not fully tested,
                or a must-test case from the app profile not fully tested)
  GO            every gate passes
It is advisory: a person owns the decision to ship.

The score and the gates use only confirmed and intermittent findings, minus
security notes below 0.8 confidence. Simulated persona results are reported
separately and never change either.

Must-test cases (run.json "must_test", copied from .qa/profile.yaml by
preflight.py) must each be linked to at least one coverage.csv row through
its case_ids column; the summary lists each case's result.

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
SOURCES = {"persona", "coverage", "edge", "code", "destructive", "exploratory", "api"}
COVERAGE_RESULTS = {"pass", "fail", "na", "not_tested"}
PERSONA_RESULTS = {"success", "fail", "gave_up"}
INTRODUCED = {"new", "pre_existing", "unknown"}
DISPOSITIONS = {"fixed", "wrong", "intentional", "didnt_matter", "open"}
PRIORITIES = ["P1", "P2", "P3", "P4"]
DEFAULT_PRIORITY = {"critical": "P1", "high": "P2", "medium": "P3", "low": "P4"}
MIN_VERIFIERS_SERIOUS = 2  # critical/high must be reproduced by two independent verifiers
SECURITY_MIN_CONFIDENCE = 0.8  # security findings below this are "needs review", not counted

# Score rubric: start at 100 and subtract per counted finding.
DEDUCTION = {"critical": 25, "high": 10, "medium": 3, "low": 1}
LOW_CAP = 10              # low-severity findings can cost at most 10 points in total
COVERAGE_TARGET = 0.70    # below 70% of applicable checks tested -> extra deduction
COVERAGE_PENALTY = 10

# Quality gates (preflight.py copies them into run.json; these are the defaults).
DEFAULT_GATES = {"max_critical": 0, "max_high": 0, "max_medium": None, "max_low": None,
                 "min_coverage": 0.7, "high_risks_tested": True, "must_tests_run": True}

ID_RE = re.compile(r"^QA-\d{3,}$")
RISK_ID_RE = re.compile(r"^R\d+$")
CASE_ID_RE = re.compile(r"^MT\d+$")


def split_ids(text: str | None) -> list[str]:
    return [i.strip() for i in (text or "").replace(";", " ").replace(",", " ").split() if i.strip()]


def gate_text(key: str, value) -> str:
    if value is None:
        return "no limit"
    if isinstance(value, bool):
        return "yes" if value else "no"
    return f"{float(value):.0%}" if key == "min_coverage" else str(value)


def risk_level(score: int) -> str:
    return "high" if score >= 6 else "medium" if score >= 3 else "low"


def validate_finding(f: dict, fid: str, run: Path, run_root: Path, errors: list[str]) -> None:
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
        if f.get("status") == "confirmed" and f.get("severity") in ("critical", "high") and verifiers < MIN_VERIFIERS_SERIOUS:
            errors.append(f"{fid}: {f.get('severity')} findings need 'verifiers' >= {MIN_VERIFIERS_SERIOUS} "
                          "(two independent verifiers reproduced it); otherwise lower to intermittent or re-verify")
        if not isinstance(f.get("oracle"), str) or not f["oracle"].strip():
            errors.append(f"{fid}: confirmed/intermittent findings need an 'oracle': what says this is wrong (a claim in "
                          "the docs, a standard, the product's own behaviour elsewhere, or 'self-evident: <crash/data loss>'); "
                          "see references/test-strategy.md §5")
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
    if f.get("priority") is not None and f.get("priority") not in PRIORITIES:
        errors.append(f"{fid}: priority must be one of {PRIORITIES} (QA's suggestion; see references/test-strategy.md §7)")
    elif f.get("priority") and f.get("severity") in DEFAULT_PRIORITY and f["priority"] != DEFAULT_PRIORITY[f["severity"]] \
            and not str(f.get("priority_reason") or "").strip():
        errors.append(f"{fid}: priority {f['priority']} differs from the usual {DEFAULT_PRIORITY[f['severity']]} for a "
                      f"{f['severity']} finding; say why in 'priority_reason' (reach, visibility, workaround...)")
    if f.get("workaround") is not None and not isinstance(f.get("workaround"), str):
        errors.append(f"{fid}: workaround must be a sentence (or leave it out)")
    pre = f.get("preconditions")
    if pre is not None and not (isinstance(pre, list) and all(isinstance(x, str) for x in pre)):
        errors.append(f"{fid}: preconditions must be a list of strings")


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

    # --- run.json: independence, smoke test, gates -------------------------------
    run_info: dict = {}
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
    independence = run_info.get("independence")
    if independence not in ("full", "partial", "none"):
        errors.append("run.json 'independence' must be set to full, partial or none (see SKILL.md, Phase 1)")
    smoke = run_info.get("smoke")
    smoke_ok = isinstance(smoke, dict) and isinstance(smoke.get("passed"), bool)
    if not smoke_ok:
        errors.append('run.json \'smoke\' must record the smoke test, e.g. {"passed": true, "notes": "home page loads, '
                      'existing_user logs in"} (references/test-strategy.md §1)')
    elif not smoke["passed"] and not str(smoke.get("notes") or "").strip():
        errors.append("run.json 'smoke' failed but has no 'notes': say what failed and what would unblock testing")
    blocked = smoke_ok and smoke["passed"] is False
    gates = dict(DEFAULT_GATES)
    raw_gates = run_info.get("quality_gates") or {}
    if not isinstance(raw_gates, dict):
        errors.append("run.json 'quality_gates' must be an object; preflight.py writes it from the config")
        raw_gates = {}
    for k, v in raw_gates.items():
        if k not in DEFAULT_GATES:
            errors.append(f"run.json quality_gates.{k} is not a known gate; known: {sorted(DEFAULT_GATES)}")
        elif k.startswith("max_") and v is not None and (isinstance(v, bool) or not isinstance(v, int) or v < 0):
            errors.append(f"run.json quality_gates.{k} must be a whole number >= 0 or null; got {v!r}")
        elif k == "min_coverage" and (isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 1):
            errors.append(f"run.json quality_gates.min_coverage must be between 0 and 1; got {v!r}")
        elif k in ("high_risks_tested", "must_tests_run") and not isinstance(v, bool):
            errors.append(f"run.json quality_gates.{k} must be true or false; got {v!r}")
        else:
            gates[k] = v

    # --- must-test cases from the app profile (copied into run.json by preflight.py) ---
    cases: dict[str, dict] = {}
    raw_cases = run_info.get("must_test") or []
    if not isinstance(raw_cases, list):
        errors.append("run.json 'must_test' must be a list; preflight.py writes it from .qa/profile.yaml")
        raw_cases = []
    for c in raw_cases:
        if not isinstance(c, dict) or not CASE_ID_RE.match(str(c.get("id", ""))) or c["id"] in cases:
            errors.append(f"run.json must_test entry {c!r} is malformed; never edit it by hand, re-run preflight.py")
            continue
        cases[c["id"]] = {**c, "rows": []}

    # --- findings ---------------------------------------------------------------
    findings: list[dict] = []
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
            validate_finding(f, str(f.get("id", f"line {n}")), run, run_root, errors)
            findings.append(f)
        for dup in [i for i, c in Counter(f.get("id") for f in findings).items() if c > 1]:
            errors.append(f"{dup}: id used more than once")
    known_ids = {f.get("id") for f in findings}
    status_of = {f.get("id"): f.get("status") for f in findings}

    # --- risks ------------------------------------------------------------------
    risks: dict[str, dict] = {}
    rpath = run / "risks.csv"
    if rpath.exists():
        with rpath.open(newline="") as fh:
            for n, row in enumerate(csv.DictReader(fh), 2):
                rid = (row.get("id") or "").strip()
                if not RISK_ID_RE.match(rid):
                    errors.append(f"risks.csv line {n}: id must look like R1")
                    continue
                if rid in risks:
                    errors.append(f"risks.csv line {n}: {rid} is used more than once")
                    continue
                for col in ("area", "risk"):
                    if not (row.get(col) or "").strip():
                        errors.append(f"risks.csv line {n}: '{col}' is empty")
                scores = []
                for col in ("likelihood", "impact"):
                    val = (row.get(col) or "").strip()
                    if val not in ("1", "2", "3"):
                        errors.append(f"risks.csv line {n}: {col} must be 1, 2 or 3 "
                                      "(text containing a comma must be in double quotes)")
                    else:
                        scores.append(int(val))
                score = scores[0] * scores[1] if len(scores) == 2 else 0
                risks[rid] = {**row, "id": rid, "score": score, "level": risk_level(score), "rows": []}
    elif not blocked:
        errors.append("risks.csv missing: write the risk analysis before testing (references/test-strategy.md §3)")
    if not risks and not blocked and rpath.exists():
        errors.append("risks.csv has no rows: list what could go wrong, with likelihood and impact "
                      "(references/test-strategy.md §3)")

    # --- coverage -------------------------------------------------------------
    coverage: list[dict] = []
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
                row["result"] = res
                ids = split_ids(row.get("finding_ids"))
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
                for rid in split_ids(row.get("risk_ids")):
                    if rid not in risks:
                        errors.append(f"coverage.csv line {n}: risk {rid} is not in risks.csv "
                                      "(a note containing a comma must be in quotes)")
                    else:
                        risks[rid]["rows"].append(row)
                for cid in split_ids(row.get("case_ids")):
                    if cid not in cases:
                        errors.append(f"coverage.csv line {n}: case {cid} is not a must-test case of this run "
                                      "(run.json must_test)")
                    else:
                        cases[cid]["rows"].append(row)
                coverage.append(row)
        if not coverage:
            errors.append("coverage.csv has no rows: record what was and was not tested")

    for r in risks.values():
        tested_rows = [x for x in r["rows"] if x["result"] in ("pass", "fail")]
        untested_rows = [x for x in r["rows"] if x["result"] == "not_tested"]
        r["status"] = ("tested" if tested_rows and not untested_rows else "partial" if tested_rows else "not_tested")
        r["why"] = "; ".join(sorted({(x.get("note") or "").strip() for x in untested_rows if (x.get("note") or "").strip()}))
        if not r["rows"] and not blocked:
            errors.append(f"{r['id']} is not linked to any check: list it in risk_ids of the coverage rows that test it, "
                          "or add a not_tested row saying why it wasn't tested")

    for c in cases.values():
        tested_rows = [x for x in c["rows"] if x["result"] in ("pass", "fail")]
        untested_rows = [x for x in c["rows"] if x["result"] == "not_tested"]
        c["status"] = ("failed" if any(x["result"] == "fail" for x in c["rows"])
                       else "passed" if tested_rows and not untested_rows
                       else "partial" if tested_rows
                       else "na" if c["rows"] and all(x["result"] == "na" for x in c["rows"]) else "not_tested")
        c["why"] = "; ".join(sorted({(x.get("note") or "").strip() for x in c["rows"]
                                     if x["result"] in ("not_tested", "na") and (x.get("note") or "").strip()}))
        c["finding_ids"] = sorted({i for x in c["rows"] for i in split_ids(x.get("finding_ids"))})
        if not c["rows"] and not blocked:
            errors.append(f"must-test {c['id']} ({c.get('title')}) has no coverage.csv row: put {c['id']} in case_ids "
                          "of the rows that test it, or add a not_tested row saying why it wasn't tested")
        if c["status"] == "na" and not c["why"]:
            errors.append(f"must-test {c['id']} is only marked na: say in note why it doesn't apply to this build")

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

    # --- release recommendation -------------------------------------------------------
    no_go, unsure = [], []
    for sev in SEVERITIES:
        limit = gates.get(f"max_{sev}")
        if limit is not None and by_sev.get(sev, 0) > limit:
            no_go.append(f"{by_sev[sev]} counted {sev} finding(s); the gate allows {limit}")
    if cov < float(gates["min_coverage"]):
        unsure.append(f"coverage {cov:.0%} is below the {float(gates['min_coverage']):.0%} gate")
    high_gaps = [r["id"] for r in risks.values() if r["level"] == "high" and r["status"] != "tested"]
    if gates["high_risks_tested"] and high_gaps:
        unsure.append(f"high risk(s) not fully tested: {', '.join(high_gaps)}")
    counted_ids = {f["id"] for f in counted}
    for c in cases.values():
        real = [i for i in c["finding_ids"] if i in counted_ids]
        if c["status"] == "failed" and c.get("release_blocker") and real:
            no_go.append(f"must-test {c['id']} ({c.get('title')}) is a release blocker and failed: {', '.join(real)}")
    case_gaps = [c["id"] for c in cases.values() if c["status"] in ("partial", "not_tested")]
    if gates["must_tests_run"] and case_gaps:
        unsure.append(f"must-test case(s) not fully tested: {', '.join(case_gaps)}")
    if blocked:
        verdict, reasons = "BLOCKED", [f"the smoke test failed: {smoke.get('notes')}"]
    elif no_go:
        verdict, reasons = "NO-GO", no_go + [f"also: {u}" for u in unsure]
    elif unsure:
        verdict, reasons = "INCONCLUSIVE", unsure + ["no finding gate was exceeded, but too little was tested to recommend shipping"]
    else:
        verdict, reasons = "GO", ["every quality gate passed: " + ", ".join(f"{k} {gate_text(k, v)}" for k, v in gates.items())]

    out = ["## Summary (generated by summarize.py)", "",
           f"### Release recommendation: **{verdict}**"]
    out += [f"- {r}" for r in reasons]
    out += ["", "Advisory: worked out from the quality gates in run.json. A person owns the decision to ship.", ""]
    if blocked:
        out += ["**Health score: n/a**: the run was blocked at the smoke test, so there is nothing to score.", ""]
    else:
        out += [f"**Health score: {score}/100**, from confirmed and intermittent findings only. "
                f"Not comparable across different depths or targets.", "",
                "Score arithmetic: start at 100", *(lines or ["- no deductions"]), f"- = {score}", ""]
    out += ["| Severity | Confirmed | Intermittent | Not reproduced |", "|---|---|---|---|"]
    for sev in SEVERITIES:
        c = Counter(f["status"] for f in findings if f["severity"] == sev and f not in needs_review)
        out.append(f"| {sev} | {c.get('confirmed', 0)} | {c.get('intermittent', 0)} | {c.get('not_reproduced', 0)} |")
    kinds = Counter(f["kind"] for f in counted)
    out += ["", "**Counted findings by kind:** " + (", ".join(f"{k} {n}" for k, n in kinds.most_common()) or "none")]
    out += ["", f"**Coverage:** {len(tested)} of {len(applicable)} applicable checks tested ({cov:.0%}); "
                f"{sum(1 for r in coverage if r['result'] == 'na')} not applicable."]
    if risks:
        parts = []
        for lvl in ("high", "medium", "low"):
            group = [r for r in risks.values() if r["level"] == lvl]
            if group:
                parts.append(f"{lvl} {sum(1 for r in group if r['status'] == 'tested')}/{len(group)}")
        out += ["", "**Risks fully tested:** " + " · ".join(parts) + " (risks.csv; level = likelihood × impact)"]
    out += ["", f"**Smoke test:** {'passed' if smoke['passed'] else 'FAILED'}"
                + (f" ({smoke['notes']})" if str(smoke.get("notes") or "").strip() else ""),
            "", f"**Independence of the new-user pass:** {independence}", ""]
    if cases:
        counts = Counter(c["status"] for c in cases.values())
        label = {"passed": "passed", "failed": "failed", "partial": "partly tested", "not_tested": "not tested",
                 "na": "not applicable"}
        out += ["### Must-test cases (from the app profile)",
                " · ".join(f"{label[k]} {counts[k]}" for k in label if counts.get(k)) + f" (of {len(cases)})", "",
                "| Case | Area | Title | Result | Findings | Note |", "|---|---|---|---|---|---|"]
        for c in cases.values():
            out.append(f"| {c['id']}{' (blocker)' if c.get('release_blocker') else ''} | {c.get('area', '')} | "
                       f"{c.get('title', '')} | {label[c['status']]} | {', '.join(c['finding_ids'])} | {c['why']} |")
        out.append("")
    skipped = run_info.get("must_test_skipped") or []
    if isinstance(skipped, list) and skipped:
        out += ["Must-test cases not in this run: " + "; ".join(
            f"{x.get('id')} ({x.get('reason')})" for x in skipped if isinstance(x, dict)), ""]
    residual = sorted((r for r in risks.values() if r["status"] != "tested"),
                      key=lambda r: (-r["score"], int(r["id"][1:])))
    if residual:
        out.append("### Residual risk (not fully tested)")
        for r in residual:
            state = "partly tested" if r["status"] == "partial" else "not tested"
            out.append(f"- {r['id']} [{r['level']}, {r['likelihood']}×{r['impact']}] {r['area']}: {r['risk']}. "
                       f"{state.capitalize()}" + (f": {r['why']}" if r["why"] else ""))
        out.append("")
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

    def priority(f: dict) -> str:
        return f.get("priority") or DEFAULT_PRIORITY[f["severity"]]
    first = sorted(counted, key=lambda f: (PRIORITIES.index(priority(f)), sev_rank[f["severity"]], f["status"] != "confirmed",
                                           f.get("introduced") == "pre_existing", f["id"]))[:a.top]
    if first:
        out += ["", f"### Fix first (top {len(first)})"]
        out += [f"{i}. **{f['id']}** [{priority(f)} · {f['severity']}] {f['title']} ({f['where']})"
                for i, f in enumerate(first, 1)]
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
                       f"- Source: {f.get('oracle', '')}",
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
    print(f"summary written to {run / 'summary.md'}: recommendation {verdict}, "
          + (f"score {score}/100, " if not blocked else "")
          + f"coverage {cov:.0%}, {len(counted)} counted findings, {len(not_tested)} checks not tested")
    return 0


if __name__ == "__main__":
    sys.exit(main())
