"""The app profile: preflight validation, must-test cases in summarize.py, and carry_forward.py."""
import json
import re

import yaml

from conftest import ROOT, finding, make_run, run_script, write_yaml
from test_preflight import CREDS, WEB

DOC = (ROOT / "references" / "profile.md").read_text()
EXAMPLE = re.search(r"## 6\. Example.*?```yaml\n(.*?)```", DOC, re.S).group(1)
TEMPLATE = re.search(r"## 2\. Template.*?```yaml\n(.*?)```", DOC, re.S).group(1)


def preflight(project, profile=None, cfg=WEB, env=CREDS):
    write_yaml(project / ".qa" / "config.yaml", cfg)
    if profile is not None:
        write_yaml(project / ".qa" / "profile.yaml", profile)
    p = run_script("preflight.py", "--root", project, env=env)
    return p.returncode, json.loads(p.stdout)


def errors_for(project, profile):
    code, out = preflight(project, profile)
    assert code == 1, out
    return " | ".join(out["errors"])


# --- preflight ---------------------------------------------------------------------------

def test_documented_profiles_pass_and_cases_reach_run_json(tmp_project):
    code, out = preflight(tmp_project, TEMPLATE)
    assert code == 0, out
    code, out = preflight(tmp_project, EXAMPLE)
    assert code == 0, out
    assert out["must_test"] == ["MT1", "MT2", "MT3"]
    run = tmp_project / ".qa" / "runs" / out["run_id"]
    info = json.loads((run / "run.json").read_text())
    assert [c["id"] for c in info["must_test"]] == ["MT1", "MT2", "MT3"]
    assert info["must_test"][1]["release_blocker"] is True
    assert info["profile"]["kinds"] == ["saas"] and info["profile"]["sha256"]
    assert info["quality_gates"]["must_tests_run"] is True
    plan = (run / "test-plan.md").read_text()
    assert "| MT2 | Tasks | One user can't delete another user's task | yes | new_user |" in plan


def test_depth_and_platform_filters_skip_cases(tmp_project):
    code, out = preflight(tmp_project, EXAMPLE, cfg=WEB + "depth: quick\n")
    assert code == 0, out
    assert out["must_test"] == ["MT1", "MT2"]
    assert out["must_test_skipped"] == [{"id": "MT3", "reason": "runs only at depth standard, exhaustive"}]
    tui_only = EXAMPLE.replace("depths: [standard, exhaustive]", "platforms: [tui]")
    code, out = preflight(tmp_project, tui_only)
    assert code == 0, out
    assert out["must_test_skipped"] == [{"id": "MT3", "reason": "only for tui targets"}]


def test_no_profile_is_a_warning_not_an_error(tmp_project):
    code, out = preflight(tmp_project)
    assert code == 0, out
    assert out["profile"] is False and out["must_test"] == []
    assert any("no app profile" in w for w in out["warnings"])


def test_profile_mistakes_are_reported(tmp_project):
    case = "must_test:\n  - {id: MT1, title: t, area: a, steps: [go], expect: works}\n"
    for profile, needle in [
        ("aps: {}\n", "'aps' is not a known key"),
        ("app: {kinds: [shop]}\n", "'shop' is not a known kind"),
        ("app: {summery: x}\n", "app.summery is not a known key"),
        (case.replace("MT1", "T1"), "id must look like MT1"),
        (case + "  - {id: MT1, title: t2, area: a, charter: Explore x}\n", "id is used more than once"),
        (case.replace("expect: works", "expect: works, charter: Explore x"), "not both or neither"),
        (case.replace("steps: [go], expect: works", "expect: works"), "not both or neither"),
        (case.replace(", expect: works", ""), "needs 'expect'"),
        (case.replace("expect: works", "expect: works, roles: [admin]"), "role 'admin' is not in the config"),
        (case.replace("expect: works", "expect: works, depths: [deep]"), "depths entry 'deep'"),
        (case.replace("expect: works", "expect: works, release_blocker: maybe"), "release_blocker must be true or false"),
        (case.replace("expect: works", "expect: works, stepz: [x]"), "'stepz' is not a known key"),
        ("fragile_areas: [{area: Tasks}]\n", "fragile_areas[0] needs 'area' and 'note'"),
        ("must_test: MT1\n", "must_test must be a list"),
        ("- just a list\n", "profile must be a YAML mapping"),
        ("app: [\n", "profile is not valid YAML"),
    ]:
        assert needle in errors_for(tmp_project, profile), profile
    assert not (tmp_project / ".qa" / "runs").exists()


def test_pseudo_roles_are_accepted(tmp_project):
    code, out = preflight(tmp_project, "must_test:\n  - {id: MT1, title: t, area: a, charter: Explore x, "
                                       "roles: [logged_out, new_user, existing_user]}\n")
    assert code == 0, out


def test_secret_in_profile_is_refused(tmp_project):
    errors = errors_for(tmp_project, "test_data: ['log in with a-long-test-password']\n")
    assert "secret value appears literally in the profile" in errors


def test_carried_risks_seed_the_new_run(tmp_project):
    (tmp_project / ".qa").mkdir(exist_ok=True)
    (tmp_project / ".qa" / "risks.csv").write_text(
        "id,area,risk,likelihood,impact,note\nR1,Tasks,Lost edits,2,3,\nR2,Export,\"Broken CSV, quoting\",1,2,\n")
    code, out = preflight(tmp_project)
    assert code == 0, out
    assert out["carried_risks"] == 2
    risks = (tmp_project / ".qa" / "runs" / out["run_id"] / "risks.csv").read_text()
    assert risks.splitlines()[1:] == ["R1,Tasks,Lost edits,2,3,", "R2,Export,\"Broken CSV, quoting\",1,2,"]
    (tmp_project / ".qa" / "risks.csv").write_text("risk,score\nx,1\n")
    code, out = preflight(tmp_project)
    assert code == 1 and any(".qa/risks.csv must start with the header" in e for e in out["errors"])


def test_every_app_kind_has_a_checklist():
    text = (ROOT / "references" / "app-kinds.md").read_text()
    kinds = re.search(r"APP_KINDS = \[(.*?)\]", (ROOT / "scripts" / "preflight.py").read_text(), re.S).group(1)
    for kind in re.findall(r'"(\w+)"', kinds):
        assert re.search(rf"^## {kind}$", text, re.M), kind


# --- summarize.py ----------------------------------------------------------------------------

CASES = [{"id": "MT1", "title": "Dashboard count follows deletes", "area": "Dashboard", "steps": ["x"], "expect": "y"},
         {"id": "MT2", "title": "No cross-account delete", "area": "Tasks", "steps": ["x"], "expect": "y",
          "release_blocker": True}]


def summarize(run):
    return run_script("summarize.py", run)


def test_every_case_needs_a_coverage_row(tmp_path):
    run = make_run(tmp_path, [], ["Dashboard,count,pass,,,,MT1", "Tasks,ghost,pass,,,,MT9"],
                   extra_run={"must_test": CASES})
    p = summarize(run)
    assert p.returncode == 1
    assert "must-test MT2 (No cross-account delete) has no coverage.csv row" in p.stdout
    assert "case MT9 is not a must-test case of this run" in p.stdout


def test_all_cases_passed_gives_go_and_a_table(tmp_path):
    run = make_run(tmp_path, [], ["Dashboard,count,pass,,,,MT1", "Tasks,cross-account delete,pass,,,,MT2"],
                   extra_run={"must_test": CASES, "must_test_skipped": [{"id": "MT3", "reason": "runs only at depth exhaustive"}]})
    p = summarize(run)
    assert p.returncode == 0, p.stdout
    s = (run / "summary.md").read_text()
    assert "Release recommendation: **GO**" in s
    assert "### Must-test cases (from the app profile)" in s and "passed 2 (of 2)" in s
    assert "| MT2 (blocker) | Tasks | No cross-account delete | passed |" in s
    assert "MT3 (runs only at depth exhaustive)" in s


def test_untested_case_makes_it_inconclusive(tmp_path):
    run = make_run(tmp_path, [], ["Dashboard,count,pass,,,,MT1", "Tasks,cross-account delete,not_tested,,no second account,,MT2"],
                   extra_run={"must_test": CASES})
    p = summarize(run)
    assert p.returncode == 0, p.stdout
    s = (run / "summary.md").read_text()
    assert "Release recommendation: **INCONCLUSIVE**" in s
    assert "must-test case(s) not fully tested: MT2" in s
    assert "| not tested |  | no second account |" in s
    run2 = make_run(tmp_path / "off", [], ["Dashboard,count,pass,,,,MT1", "Tasks,x,not_tested,,no second account,,MT2"],
                    extra_run={"must_test": CASES, "quality_gates": {"must_tests_run": False, "min_coverage": 0.5}})
    assert summarize(run2).returncode == 0
    s2 = (run2 / "summary.md").read_text()
    assert "Release recommendation: **GO**" in s2 and "| not tested |" in s2  # still reported, just not gated


def test_failed_blocker_is_no_go_even_for_a_low_finding(tmp_path):
    f = finding(severity="low")
    run = make_run(tmp_path, [f], ["Dashboard,count,pass,,,,MT1", "Tasks,cross-account delete,fail,QA-001,,,MT2"],
                   extra_run={"must_test": CASES})
    assert summarize(run).returncode == 0
    s = (run / "summary.md").read_text()
    assert "Release recommendation: **NO-GO**" in s
    assert "must-test MT2 (No cross-account delete) is a release blocker and failed: QA-001" in s
    # The same failure on a case that isn't a blocker only reports it.
    cases = [CASES[0], {**CASES[1], "release_blocker": False}]
    run2 = make_run(tmp_path / "nb", [f], ["Dashboard,count,pass,,,,MT1", "Tasks,x,fail,QA-001,,,MT2"],
                    extra_run={"must_test": cases})
    assert summarize(run2).returncode == 0
    s2 = (run2 / "summary.md").read_text()
    assert "Release recommendation: **GO**" in s2 and "| failed | QA-001 |" in s2


def test_blocked_run_does_not_need_case_rows(tmp_path):
    run = make_run(tmp_path, [], ["All,everything,not_tested,,blocked: smoke test failed,"], risks=[],
                   independence="none", extra_run={"must_test": CASES, "smoke": {"passed": False, "notes": "server down"}})
    p = summarize(run)
    assert p.returncode == 0, p.stdout
    assert "**BLOCKED**" in (run / "summary.md").read_text()


# --- carry_forward.py -----------------------------------------------------------------------

def test_carry_forward_needs_a_summarized_run(tmp_path):
    run = make_run(tmp_path, [], ["Login,valid,pass,,"])
    p = run_script("carry_forward.py", run, "--root", tmp_path)
    assert p.returncode == 1 and "summarize.py" in p.stdout


def test_carry_forward_saves_risks_map_and_suggests_cases(tmp_path):
    crit = finding(id="QA-001", severity="critical", verifiers=2, title="Any user can delete any task",
                   where="Tasks > delete", steps=["As B, POST /tasks/1/delete"], expected="403")
    covered = finding(id="QA-002", severity="high", verifiers=2, title="Count stale")
    run = make_run(tmp_path, [crit, covered], ["Tasks,delete,fail,QA-001,", "Dashboard,count,fail,QA-002,,,MT1"],
                   extra_run={"must_test": CASES[:1]}, evidence=["evidence/qa-001.png"])
    (run / "inventory.md").write_text("# Inventory\n- /tasks\n- /dashboard\n")
    assert summarize(run).returncode == 0
    write_yaml(tmp_path / ".qa" / "profile.yaml", "must_test:\n  - {id: MT4, title: t, area: a, charter: Explore x}\n")
    p = run_script("carry_forward.py", run, "--root", tmp_path)
    assert p.returncode == 0, p.stdout
    out = json.loads(p.stdout)
    assert out["suggested_cases"] == 1  # QA-002 was found by a must-test case already
    assert (tmp_path / ".qa" / "risks.csv").read_text() == (run / "risks.csv").read_text()
    app_map = (tmp_path / ".qa" / "app-map.md").read_text()
    assert "carried forward" in app_map.lower() and "- /dashboard" in app_map
    sugg = (run / "profile-suggestions.md").read_text()
    block = yaml.safe_load(re.search(r"```yaml\n(.*?)```", sugg, re.S).group(1))
    case = block["must_test"][0]
    assert case["id"] == "MT5" and case["release_blocker"] is True
    assert case["title"] == "Regression: Any user can delete any task" and case["expect"] == "403"
    assert case["steps"] == ["As B, POST /tasks/1/delete"] and "QA-001" in case["note"]
    # The suggested case is valid profile syntax.
    code, pout = preflight(tmp_path / "check", yaml.safe_dump(block))
    assert code == 0, pout


def test_carry_forward_keeps_old_risks_after_a_blocked_run(tmp_path):
    run = make_run(tmp_path, [], ["All,everything,not_tested,,blocked: smoke test failed,"], risks=[],
                   independence="none", extra_run={"smoke": {"passed": False, "notes": "server down"}})
    assert summarize(run).returncode == 0
    (tmp_path / ".qa" / "risks.csv").write_text("id,area,risk,likelihood,impact,note\nR1,Tasks,Lost edits,2,3,\n")
    p = run_script("carry_forward.py", run, "--root", tmp_path)
    assert p.returncode == 0, p.stdout
    assert "Lost edits" in (tmp_path / ".qa" / "risks.csv").read_text()
    assert "starter profile" in (run / "profile-suggestions.md").read_text()


def test_eval_profile_case_passes_preflight(tmp_path):
    import shutil
    case = ROOT / "evals" / "web-profile-must-tests" / "files"
    shutil.copytree(case, tmp_path, dirs_exist_ok=True)
    env = dict(line.split("=", 1) for line in (case / ".qa" / "credentials.env").read_text().splitlines()
               if "=" in line and not line.startswith("#"))
    p = run_script("preflight.py", "--root", tmp_path, env={k: v.strip().strip('"') for k, v in env.items()})
    out = json.loads(p.stdout)
    assert p.returncode == 0, out
    assert out["must_test"] == ["MT1", "MT2", "MT3"] and out["must_test_skipped"][0]["id"] == "MT4"
