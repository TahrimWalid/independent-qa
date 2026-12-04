from conftest import finding, make_run, run_script


def summarize(run, *extra):
    return run_script("summarize.py", run, *extra)


def test_valid_run_writes_summary_and_score(tmp_path):
    run = make_run(tmp_path, [finding()], ["Dashboard,count,fail,QA-001,", "Login,valid,pass,,"])
    p = summarize(run)
    assert p.returncode == 0, p.stdout
    summary = (run / "summary.md").read_text()
    assert "Health score: 97/100" in summary
    assert "1 × medium = −3" in summary
    assert "Release recommendation: **GO**" in summary
    assert "**Counted findings by kind:** functional 1" in summary
    assert "**Risks fully tested:** high 1/1" in summary
    assert "**Smoke test:** passed (home page loads; existing_user logs in)" in summary
    assert "Residual risk" not in summary
    assert (run / "docs-issues.md").exists()


def test_missing_evidence_is_rejected(tmp_path):
    run = make_run(tmp_path, [finding(evidence=["evidence/nope.png"])], ["a,b,fail,QA-001,"])
    p = summarize(run)
    assert p.returncode == 1
    assert "evidence file not found" in p.stdout
    assert not (run / "summary.md").exists()


def test_evidence_outside_run_is_rejected(tmp_path):
    (tmp_path / "outside.png").write_text("x")
    run = make_run(tmp_path, [finding(evidence=["../../../outside.png"])], ["a,b,fail,QA-001,"])
    p = summarize(run)
    assert p.returncode == 1
    assert "inside the run directory" in p.stdout


def test_critical_needs_two_verifiers(tmp_path):
    run = make_run(tmp_path, [finding(severity="critical", verifiers=1)], ["a,b,fail,QA-001,"])
    p = summarize(run)
    assert p.returncode == 1
    assert "verifiers" in p.stdout
    run2 = make_run(tmp_path / "x", [finding(severity="critical", verifiers=2)], ["a,b,fail,QA-001,"])
    assert summarize(run2).returncode == 0


def test_bad_field_types_are_reported_not_crashing(tmp_path):
    run = make_run(tmp_path, [finding(verifiers="two", steps=[1, 2], repro="0/2")], ["a,b,fail,QA-001,"])
    p = summarize(run)
    assert p.returncode == 1
    assert "Traceback" not in p.stdout + p.stderr
    for needle in ("'verifiers' must be a whole number", "list of strings", "'repro' 0/2"):
        assert needle in p.stdout, needle


def test_unverified_and_unexplained_not_tested_are_rejected(tmp_path):
    run = make_run(tmp_path, [finding(status="unverified")], ["a,b,not_tested,,", "a,c,fail,,"])
    p = summarize(run)
    assert p.returncode == 1
    assert "still 'unverified'" in p.stdout
    assert "'not_tested' needs a reason" in p.stdout
    assert "a 'fail' must list its finding id" in p.stdout


def test_fail_resting_on_not_reproduced_finding_is_rejected(tmp_path):
    run = make_run(tmp_path, [finding(status="not_reproduced")], ["a,b,fail,QA-001,"])
    p = summarize(run)
    assert p.returncode == 1
    assert "not_reproduced" in p.stdout


def test_low_confidence_security_is_not_counted(tmp_path):
    f = finding(kind="security", severity="high", verifiers=2, confidence=0.5)
    run = make_run(tmp_path, [f], ["security,isolation,fail,QA-001,"])
    p = summarize(run)
    assert p.returncode == 0, p.stdout
    summary = (run / "summary.md").read_text()
    assert "Health score: 100/100" in summary
    assert "needs review" in summary


def test_security_needs_confidence(tmp_path):
    run = make_run(tmp_path, [finding(kind="security")], ["a,b,fail,QA-001,"])
    p = summarize(run)
    assert p.returncode == 1
    assert "confidence" in p.stdout


def test_lows_are_capped_and_low_coverage_costs_ten(tmp_path):
    findings = [finding(id=f"QA-{i:03d}", severity="low", fingerprint=str(i)) for i in range(1, 16)]
    rows = [f"a,c{i},fail,QA-{i:03d}," for i in range(1, 16)] + [f"a,n{i},not_tested,,budget" for i in range(20)]
    run = make_run(tmp_path, findings, rows)
    p = summarize(run)
    assert p.returncode == 0, p.stdout
    summary = (run / "summary.md").read_text()
    assert "(capped)" in summary
    assert "Health score: 80/100" in summary  # 100 - 10 (low cap) - 10 (coverage 43% < 70%)


def test_independence_must_be_recorded(tmp_path):
    run = make_run(tmp_path, [], ["a,b,pass,,"], independence=None)
    p = summarize(run)
    assert p.returncode == 1
    assert "independence" in p.stdout


def test_previous_run_comparison(tmp_path):
    old = make_run(tmp_path / "old", [finding(fingerprint="web:dash:count"),
                                      finding(id="QA-002", fingerprint="web:gone", title="Old bug")],
                   ["a,b,fail,QA-001 QA-002,"])
    new = make_run(tmp_path / "new", [finding(id="QA-007", fingerprint="web:dash:count"),
                                      finding(id="QA-008", fingerprint="web:new", title="New bug")],
                   ["a,b,fail,QA-007;QA-008,"])
    p = summarize(new, "--previous", old)
    assert p.returncode == 0, p.stdout
    summary = (new / "summary.md").read_text()
    assert "New this run: QA-008" in summary
    assert "QA-007 (was QA-001)" in summary
    assert "QA-002: Old bug" in summary


def test_bad_previous_fails_before_writing_anything(tmp_path):
    run = make_run(tmp_path, [finding()], ["a,b,fail,QA-001,"])
    p = summarize(run, "--previous", tmp_path / "missing")
    assert p.returncode == 1
    assert not (run / "summary.md").exists()
    assert not (run / "docs-issues.md").exists()


def test_docs_findings_go_to_docs_issues(tmp_path):
    run = make_run(tmp_path, [finding(kind="docs", title="README says --port, flag is --listen")], ["docs,readme,fail,QA-001,"])
    assert summarize(run).returncode == 0
    assert "README says --port" in (run / "docs-issues.md").read_text()


def test_trust_report_reads_runs(tmp_path):
    run = make_run(tmp_path, [finding(disposition="fixed"), finding(id="QA-002", disposition="wrong", fingerprint="2"),
                              finding(id="QA-003", kind="security", confidence=0.4, fingerprint="3")],
                   ["a,b,fail,QA-001 QA-002 QA-003,"], extra_run={"calibration": {"seeded": 6, "found": 5}})
    assert summarize(run).returncode == 0
    p = run_script("trust_report.py", "--qa-dir", tmp_path / ".qa")
    assert p.returncode == 0, p.stdout
    assert "Seeded-bug catch rate: 5/6" in p.stdout
    assert "Reviewed findings: 2" in p.stdout
    assert "| 01234567 | standard | GO | 94 |" in p.stdout  # QA-003 is a low-confidence note, not counted
    row = [line for line in p.stdout.splitlines() if line.startswith("| 2026")][0]
    assert row.split("|")[7].strip() == "2"


# --- smoke test, risks, release recommendation, oracle, priority ---------------------------

def test_smoke_test_must_be_recorded(tmp_path):
    run = make_run(tmp_path, [], ["a,b,pass,,"], extra_run={"smoke": None})
    p = summarize(run)
    assert p.returncode == 1
    assert "'smoke' must record the smoke test" in p.stdout


def test_failed_smoke_test_needs_notes(tmp_path):
    run = make_run(tmp_path, [], ["a,b,pass,,"], extra_run={"smoke": {"passed": False}})
    p = summarize(run)
    assert p.returncode == 1
    assert "has no 'notes'" in p.stdout


def test_failed_smoke_test_blocks_the_run(tmp_path):
    crash = finding(title="Login returns 500", severity="critical", kind="crash", verifiers=2, where="/login",
                    oracle="Self-evident: a server error on the only way in")
    run = make_run(tmp_path, [crash], ["Login,existing_user logs in,fail,QA-001,",
                                       "Everything else,all planned checks,not_tested,,blocked: nobody can log in"],
                   extra_run={"smoke": {"passed": False, "notes": "login returns HTTP 500 for every account"}}, risks=[])
    p = summarize(run)
    assert p.returncode == 0, p.stdout
    summary = (run / "summary.md").read_text()
    assert "Release recommendation: **BLOCKED**" in summary
    assert "the smoke test failed: login returns HTTP 500 for every account" in summary
    assert "Health score: n/a" in summary
    assert "Score arithmetic" not in summary


def test_risks_are_required_unless_blocked(tmp_path):
    run = make_run(tmp_path, [], ["a,b,pass,,"])
    (run / "risks.csv").unlink()
    p = summarize(run)
    assert p.returncode == 1
    assert "risks.csv missing" in p.stdout
    run2 = make_run(tmp_path / "x", [], ["a,b,pass,,"], risks=[])
    p2 = summarize(run2)
    assert p2.returncode == 1
    assert "risks.csv has no rows" in p2.stdout


def test_risks_are_validated_and_traced_to_checks(tmp_path):
    run = make_run(tmp_path, [], ["a,b,pass,,,R1", "a,c,pass,,,R9"],
                   risks=["R1,Tasks,loses data,2,3,", "R1,Tasks,duplicate,1,1,", "X2,Login,bad id,1,1,",
                          "R3,Login,locked out,4,1,", "R4,Export,never linked to a check,1,2,", "R5,,no area,1,1,"])
    p = summarize(run)
    assert p.returncode == 1
    for needle in ("R1 is used more than once", "id must look like R1", "likelihood must be 1, 2 or 3",
                   "risk R9 is not in risks.csv", "R4 is not linked to any check", "'area' is empty"):
        assert needle in p.stdout, needle


def test_counted_high_finding_is_no_go(tmp_path):
    run = make_run(tmp_path, [finding(severity="high", verifiers=2)], ["Dashboard,count,fail,QA-001,"])
    p = summarize(run)
    assert p.returncode == 0, p.stdout
    summary = (run / "summary.md").read_text()
    assert "Release recommendation: **NO-GO**" in summary
    assert "1 counted high finding(s); the gate allows 0" in summary


def test_intermittent_high_also_counts_against_the_gate(tmp_path):
    run = make_run(tmp_path, [finding(severity="high", status="intermittent", repro="1/3")], ["Dashboard,count,fail,QA-001,"])
    assert summarize(run).returncode == 0
    assert "Release recommendation: **NO-GO**" in (run / "summary.md").read_text()


def test_quality_gates_come_from_run_json(tmp_path):
    run = make_run(tmp_path, [finding(severity="high", verifiers=2)], ["Dashboard,count,fail,QA-001,"],
                   extra_run={"quality_gates": {"max_high": 1}})
    assert summarize(run).returncode == 0
    assert "Release recommendation: **GO**" in (run / "summary.md").read_text()
    strict = make_run(tmp_path / "x", [finding()], ["Dashboard,count,fail,QA-001,"],
                      extra_run={"quality_gates": {"max_medium": 0}})
    assert summarize(strict).returncode == 0
    assert "Release recommendation: **NO-GO**" in (strict / "summary.md").read_text()


def test_low_coverage_is_inconclusive(tmp_path):
    run = make_run(tmp_path, [], ["a,b,not_tested,,no time left", "a,c,not_tested,,no time left"])
    assert summarize(run).returncode == 0
    summary = (run / "summary.md").read_text()
    assert "Release recommendation: **INCONCLUSIVE**" in summary
    assert "coverage 33% is below the 70% gate" in summary


def test_untested_high_risk_is_inconclusive_and_listed_as_residual(tmp_path):
    rows = [f"Tasks,check {i},pass,,,R1" for i in range(8)] + [
        "Export,formula cells,not_tested,,no time left,R2", "Export,encoding,pass,,,R2",
        "Billing,refund twice,not_tested,,needs a payment sandbox,R3"]
    run = make_run(tmp_path, [], rows, risks=["R1,Tasks,loses data,2,3,", "R2,Export,CSV injection,3,2,",
                                              "R3,Billing,double refund,1,3,"])
    p = summarize(run)
    assert p.returncode == 0, p.stdout
    summary = (run / "summary.md").read_text()
    assert "Release recommendation: **INCONCLUSIVE**" in summary
    assert "high risk(s) not fully tested: R2" in summary
    assert "R2 [high, 3×2] Export: CSV injection. Partly tested: no time left" in summary
    assert "R3 [medium, 1×3] Billing: double refund. Not tested: needs a payment sandbox" in summary
    assert summary.index("- R2 [") < summary.index("- R3 [")
    assert "**Risks fully tested:** high 1/2 · medium 0/1" in summary


def test_confirmed_findings_need_an_oracle(tmp_path):
    f = finding()
    del f["oracle"]
    run = make_run(tmp_path, [f, finding(id="QA-002", status="not_reproduced", oracle=None)], ["a,b,fail,QA-001,"])
    p = summarize(run)
    assert p.returncode == 1
    assert "QA-001: confirmed/intermittent findings need an 'oracle'" in p.stdout
    assert "QA-002" not in p.stdout


def test_priority_is_validated_and_orders_fix_first(tmp_path):
    bad = make_run(tmp_path / "bad", [finding(priority="urgent", preconditions="logged in")], ["a,b,fail,QA-001,"])
    p = summarize(bad)
    assert p.returncode == 1
    assert "priority must be one of" in p.stdout
    assert "preconditions must be a list" in p.stdout
    findings = [finding(id="QA-001", fingerprint="1"),
                finding(id="QA-002", severity="low", priority="P1", fingerprint="2", title="Checkout total label is wrong")]
    unexplained = make_run(tmp_path / "why", findings, ["a,b,fail,QA-001 QA-002,"])
    p = summarize(unexplained)
    assert p.returncode == 1
    assert "QA-002: priority P1 differs from the usual P4" in p.stdout
    findings[1]["priority_reason"] = "Every customer sees it on the checkout page"
    run = make_run(tmp_path / "ok", findings, ["a,b,fail,QA-001 QA-002,"])
    assert summarize(run).returncode == 0, "valid priorities"
    summary = (run / "summary.md").read_text()
    first = summary[summary.index("### Fix first"):]
    assert first.index("QA-002") < first.index("QA-001")
    assert "[P1 · low]" in first and "[P3 · medium]" in first


def test_broken_quality_gates_are_reported_not_crashing(tmp_path):
    run = make_run(tmp_path, [], ["a,b,pass,,"], extra_run={"quality_gates": {"min_coverage": "high", "max_high": -1,
                                                                             "max_blocker": 0}})
    p = summarize(run)
    assert p.returncode == 1
    assert "Traceback" not in p.stdout + p.stderr
    for needle in ("min_coverage must be between 0 and 1", "max_high must be a whole number", "max_blocker is not a known gate"):
        assert needle in p.stdout, needle
