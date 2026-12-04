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
    assert "| 01234567 | standard | 94 |" in p.stdout  # QA-003 is a low-confidence note, not counted
    row = [line for line in p.stdout.splitlines() if line.startswith("| 2026")][0]
    assert row.split("|")[6].strip() == "2"
