import json

from conftest import run_script, write_yaml

WEB = """
target: {type: web, url: "http://127.0.0.1:8765"}
environment: local
in_scope: {domains: ["127.0.0.1"]}
accounts:
  - {role: existing_user, email_env: QA_USER_EMAIL, password_env: QA_USER_PASSWORD}
side_effects: []
"""
CREDS = {"QA_USER_EMAIL": "qa@example.test", "QA_USER_PASSWORD": "a-long-test-password"}


def preflight(project, text, env=None):
    write_yaml(project / ".qa" / "config.yaml", text)
    p = run_script("preflight.py", "--root", project, env=env)
    return p.returncode, json.loads(p.stdout)


def test_valid_web_config_creates_run(tmp_project):
    code, out = preflight(tmp_project, WEB, CREDS)
    assert code == 0, out
    run = tmp_project / ".qa" / "runs" / out["run_id"]
    for name in ("run.json", "findings.jsonl", "coverage.csv", "persona_goals.csv", "progress.md", "logs/actions.jsonl"):
        assert (run / name).exists(), name
    info = json.loads((run / "run.json").read_text())
    assert info["allowed_actions"]["delete_data"] == "none"  # safe default
    assert "a-long-test-password" not in (run / "run.json").read_text()
    assert "a-long-test-password" not in json.dumps(out)


def test_missing_credentials_are_errors(tmp_project):
    code, out = preflight(tmp_project, WEB)
    assert code == 1
    assert any("QA_USER_PASSWORD" in e for e in out["errors"])
    assert not (tmp_project / ".qa" / "runs").exists()


def test_production_refuses_risky_actions(tmp_project):
    cfg = WEB.replace("environment: local", "environment: production") + \
        "allowed_actions: {delete_data: own_only, payments: test_mode, destructive_account_tests: true}\n"
    code, out = preflight(tmp_project, cfg, CREDS)
    assert code == 1
    text = " ".join(out["errors"])
    for key in ("delete_data", "payments", "destructive_account_tests"):
        assert key in text


def test_secret_written_in_config_is_refused(tmp_project):
    cfg = WEB + "# a-long-test-password\n"
    code, out = preflight(tmp_project, cfg, CREDS)
    assert code == 1
    assert any("appears literally" in e for e in out["errors"])


def test_password_key_in_config_is_refused(tmp_project):
    cfg = WEB.replace("password_env: QA_USER_PASSWORD", "password: hunter2")
    code, out = preflight(tmp_project, cfg, CREDS)
    assert code == 1
    assert any("'password' is written in the config" in e for e in out["errors"])


def test_malformed_config_gives_errors_not_tracebacks(tmp_project):
    for text, needle in [
        ("- a\n- b\n", "must be a YAML mapping"),
        (WEB.replace('domains: ["127.0.0.1"]', "domains: 127.0.0.1"), "in_scope.domains must be a list"),
        (WEB.replace("accounts:\n  - {role", "accounts:\n  {role").replace("QA_USER_PASSWORD}", "QA_USER_PASSWORD}"),
         "accounts must be a list"),
        (WEB + "limits: {max_hours: -1}\n", "limits.max_hours"),
        (WEB + "lab: {machines: [a, b]}\n", "lab.machines must be a mapping"),
    ]:
        code, out = preflight(tmp_project, text, CREDS)
        assert code == 1, text
        assert any(needle in e for e in out["errors"]), (needle, out["errors"])


def test_url_host_must_be_in_scope(tmp_project):
    code, out = preflight(tmp_project, WEB.replace('["127.0.0.1"]', '["example.test"]'), CREDS)
    assert code == 1
    assert any("not listed in in_scope.domains" in e for e in out["errors"])


def test_lab_never_touch_cannot_be_in_scope(tmp_project):
    cfg = """
target: {type: cli, command: ["true"]}
environment: local
in_scope: {hosts: ["10.0.0.5", "10.0.0.9"]}
side_effects: []
lab: {never_touch: ["10.0.0.9"], machines: {box: "10.0.0.5"}}
"""
    code, out = preflight(tmp_project, cfg)
    assert code == 1
    assert any("both lab.never_touch and in_scope" in e for e in out["errors"])


def test_simulation_needs_snapshots_and_is_refused_in_production(tmp_project):
    cfg = """
target: {type: cli, command: ["true"]}
environment: production
in_scope: {hosts: ["10.0.0.5"]}
side_effects: []
lab: {machines: {box: "10.0.0.5"}}
lab_simulation: {enabled: true, scenarios: [{name: s, run_on: box, targets: [box], command: "true", expect: x}]}
"""
    code, out = preflight(tmp_project, cfg)
    assert code == 1
    text = " ".join(out["errors"])
    assert "not allowed when environment is production" in text
    assert "lab.snapshot.create" in text


def test_signup_pattern_needs_placeholders(tmp_project):
    code, out = preflight(tmp_project, WEB + 'signup: {allowed: true, email_pattern: "qa@example.test"}\n', CREDS)
    assert code == 1
    assert any("{run} and {persona}" in e for e in out["errors"])


def test_version_command_accepts_a_string(tmp_project):
    cfg = WEB.replace('url: "http://127.0.0.1:8765"', 'url: "http://127.0.0.1:8765", version_command: "python3 --version"')
    code, out = preflight(tmp_project, cfg, CREDS)
    assert code == 0, out
    info = json.loads((tmp_project / ".qa" / "runs" / out["run_id"] / "run.json").read_text())
    assert info["app_version"].startswith("Python")


def test_production_forces_one_agent(tmp_project):
    cfg = WEB.replace("environment: local", "environment: production")
    code, out = preflight(tmp_project, cfg, CREDS)
    assert code == 0, out
    assert out["limits"]["parallel_agents"] == 1
