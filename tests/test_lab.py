import json

from conftest import run_script, write_yaml

CFG = """
target: {type: cli, command: ["true"]}
environment: local
in_scope: {hosts: ["10.0.0.5", "10.0.0.7"]}
side_effects: []
lab:
  never_touch: ["devserver3", "10.0.0.9"]
  machines: {target-box: "10.0.0.5", attacker: "10.0.0.7", vps: "10.0.0.9"}
  snapshot: {create: "echo create {host} {name}", restore: "echo restore {host} {name}", name: "pre-qa-{run}"}
lab_simulation:
  enabled: true
  scenarios:
    - {name: brute, run_on: attacker, targets: [target-box], command: "echo simulated", expect: "alert", max_minutes: 1}
"""


def setup(tmp_path, text=CFG):
    cfg = write_yaml(tmp_path / "config.yaml", text)
    run = tmp_path / "run"
    (run / "logs").mkdir(parents=True)
    (run / "run.json").write_text("{}")
    return cfg, run


def lab(cfg, run, *args):
    return run_script("lab.py", *args, "--config", cfg, "--run-dir", run)


def test_full_flow_snapshot_simulate_restore(tmp_path):
    cfg, run = setup(tmp_path)
    p = lab(cfg, run, "simulate", "--scenario", "brute")
    assert p.returncode == 1 and "snapshot these target machines first" in p.stdout
    assert lab(cfg, run, "snapshot", "--machine", "target-box").returncode == 0
    p = lab(cfg, run, "simulate", "--scenario", "brute")
    assert p.returncode == 0, p.stdout
    assert "simulated" in (run / "logs" / "sim-brute.log").read_text()
    status = json.loads(lab(cfg, run, "status").stdout)
    assert status["still_to_restore"] == ["target-box"]
    assert lab(cfg, run, "restore-all").returncode == 0
    status = json.loads(lab(cfg, run, "status").stdout)
    assert status["still_to_restore"] == []
    actions = (run / "logs" / "actions.jsonl").read_text().splitlines()
    assert any('"lab:restore"' in a for a in actions)


def test_never_touch_and_unknown_machines_are_refused(tmp_path):
    cfg, run = setup(tmp_path)
    p = lab(cfg, run, "snapshot", "--machine", "vps")
    assert p.returncode == 1 and "never_touch" in p.stdout
    p = lab(cfg, run, "snapshot", "--machine", "devserver3")
    assert p.returncode == 1 and "not listed in lab.machines" in p.stdout


def test_simulation_refused_when_disabled_or_production(tmp_path):
    cfg, run = setup(tmp_path, CFG.replace("enabled: true", "enabled: false"))
    assert "not true" in lab(cfg, run, "simulate", "--scenario", "brute").stdout
    cfg, run = setup(tmp_path / "p", CFG.replace("environment: local", "environment: production"))
    assert "production" in lab(cfg, run, "simulate", "--scenario", "brute").stdout


def test_restore_all_without_restore_template_says_so(tmp_path):
    cfg, run = setup(tmp_path)
    assert lab(cfg, run, "snapshot", "--machine", "target-box").returncode == 0
    cfg2 = write_yaml(tmp_path / "config2.yaml", CFG.replace(', restore: "echo restore {host} {name}"', ""))
    p = lab(cfg2, run, "restore-all")
    assert p.returncode == 1
    assert "restore these machines by hand" in p.stdout
    assert "Traceback" not in p.stderr


def test_not_a_run_dir(tmp_path):
    cfg = write_yaml(tmp_path / "config.yaml", CFG)
    p = run_script("lab.py", "status", "--config", cfg, "--run-dir", tmp_path)
    assert p.returncode == 2
