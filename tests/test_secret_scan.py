import base64
import json
import urllib.parse
import zipfile

from conftest import run_script, write_yaml

SECRET = "Sup3r-Secret-Value!"
CFG = """
accounts:
  - {role: user, email_env: QA_USER_EMAIL, password_env: QA_USER_PASSWORD}
extra_secret_env: [APP_API_KEY]
target: {type: web, home_env: NOT_A_SECRET}
"""
ENV = {"QA_USER_EMAIL": "qa@example.test", "QA_USER_PASSWORD": SECRET, "APP_API_KEY": "key-0123456789"}


def scan(tmp_path, *paths, fix=False, env=ENV):
    cfg = write_yaml(tmp_path / "config.yaml", CFG)
    args = [*paths, "--config", cfg] + (["--fix"] if fix else [])
    p = run_script("secret_scan.py", *args, env=env)
    return p.returncode, json.loads(p.stdout)


def test_clean_dir_passes(tmp_path):
    (tmp_path / "run").mkdir()
    (tmp_path / "run" / "report.md").write_text("All fine, user qa@example.test logged in.\n")
    code, out = scan(tmp_path, tmp_path / "run")
    assert code == 0, out
    assert "QA_USER_EMAIL" not in out["secret_vars_checked"]  # identifiers are not secrets by default


def test_every_encoding_is_found_and_redacted(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    encoded = [SECRET, urllib.parse.quote(SECRET, safe=""), base64.b64encode(SECRET.encode()).decode(),
               base64.b64encode(f"qa@example.test:{SECRET}".encode()).decode(), "key-0123456789"]
    for i, e in enumerate(encoded):
        (run / f"f{i}.txt").write_text(f"before {e} after\n")
    code, out = scan(tmp_path, run)
    assert code == 1
    assert out["files_with_secrets"] == len(encoded)
    assert SECRET not in json.dumps(out)  # values are never printed
    code, out = scan(tmp_path, run, fix=True)
    assert code == 0
    for i, e in enumerate(encoded):
        text = (run / f"f{i}.txt").read_text()
        assert e not in text and "[REDACTED]" in text


def test_json_style_credentials_are_redacted_and_json_stays_valid(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    (run / "har.json").write_text(json.dumps({"password": "hunter2hunter2", "token": "abcdefghijkl", "name": "Ann"}))
    (run / "url.txt").write_text("GET /cb?api_key=zzzzzzzz&x=1\n")
    code, out = scan(tmp_path, run, fix=True)
    assert code == 0, out
    data = json.loads((run / "har.json").read_text())
    assert data == {"password": "[REDACTED]", "token": "[REDACTED]", "name": "Ann"}
    assert (run / "url.txt").read_text() == "GET /cb?api_key=[REDACTED]&x=1\n"
    code, _ = scan(tmp_path, run)
    assert code == 0  # redacted output is not reported again


def test_config_lines_naming_env_vars_are_not_flagged(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    (run / "notes.md").write_text("password_env: QA_USER_PASSWORD\ntoken_env: APP_TOKEN\n")
    code, out = scan(tmp_path, run)
    assert code == 0, out


def test_archives_with_secrets_are_deleted(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    with zipfile.ZipFile(run / "trace.zip", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("trace.network", f"Authorization: Basic xyz\nbody=pw:{SECRET}\n")
    code, out = scan(tmp_path, run)
    assert code == 1 and out["findings"][0]["type"] == "archive"
    code, out = scan(tmp_path, run, fix=True)
    assert code == 0
    assert not (run / "trace.zip").exists()
    assert out["deleted"]


def test_unset_variable_or_missing_path_is_incomplete(tmp_path):
    (tmp_path / "run").mkdir()
    env = {k: v for k, v in ENV.items() if k != "APP_API_KEY"}
    code, out = scan(tmp_path, tmp_path / "run", env=env)
    assert code == 2
    assert "APP_API_KEY" in out["error"]
    code, out = scan(tmp_path, tmp_path / "run", tmp_path / "no-such-dir")
    assert code == 2
    assert "no-such-dir" in out["error"]


def test_generic_token_shapes(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    (run / "log.txt").write_text("Authorization: Bearer abcdefghijklmnopqrstuvwxyz012345\n"
                                 "key ghp_" + "a" * 36 + "\n-----BEGIN RSA PRIVATE KEY-----\n")
    code, out = scan(tmp_path, run)
    assert code == 1
    whats = {h["what"] for h in out["findings"][0]["hits"]}
    assert {"generic:bearer_token", "generic:github_token", "generic:private_key"} <= whats
