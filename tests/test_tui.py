import json
import shutil
import subprocess
import uuid

import pytest

from conftest import run_script

pytestmark = pytest.mark.skipif(not shutil.which("tmux"), reason="tmux is not installed")


@pytest.fixture
def session():
    name = "t" + uuid.uuid4().hex[:8]
    yield name
    run_script("tui.py", "stop", "--name", name)


def test_start_wait_type_status(session, tmp_path):
    p = run_script("tui.py", "start", "--name", session, "--cols", "60", "--rows", "10", "--isolate", tmp_path / "sb",
                   "--", "sh", "-c", 'echo "home=$HOME"; read line; echo "got:$line"; exit 3')
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout)["size"] == "60x10"
    assert run_script("tui.py", "wait", "--name", session, "--text", "home=", "--timeout", "10").returncode == 0
    run_script("tui.py", "type", "--name", session, "--enter", "O'Brien")
    assert run_script("tui.py", "wait", "--name", session, "--text", r"\[iqa\] exit=", "--timeout", "10").returncode == 0
    screen = run_script("tui.py", "snap", "--name", session).stdout
    assert "got:O'Brien" in screen
    assert f"home={tmp_path / 'sb' / 'home'}" in screen.replace("\n", "")  # long paths wrap at 60 columns
    status = json.loads(run_script("tui.py", "status", "--name", session).stdout)
    assert status["app_exited"] and status["exit_code"] == 3 and status["terminal_restored"] is True


def test_pass_env_secret_reaches_app_but_not_command_lines(session, monkeypatch):
    secret = "pw-" + uuid.uuid4().hex
    p = run_script("tui.py", "start", "--name", session, "--pass-env", "IQA_TEST_SECRET",
                   "--", "sh", "-c", 'echo "len=${#IQA_TEST_SECRET}"; sleep 30', env={"IQA_TEST_SECRET": secret})
    assert p.returncode == 0, p.stderr
    assert secret not in p.stdout
    assert run_script("tui.py", "wait", "--name", session, "--text", "len=", "--timeout", "10").returncode == 0
    assert f"len={len(secret)}" in run_script("tui.py", "snap", "--name", session).stdout
    ps = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True).stdout
    assert secret not in ps


def test_type_from_env_and_missing_session(session):
    p = run_script("tui.py", "type", "--name", "nosuch" + session, "hello")
    assert p.returncode != 0 and "no session named" in p.stderr
    p = run_script("tui.py", "type", "--name", session, "--from-env", "IQA_UNSET_VAR")
    assert p.returncode != 0 and "not set" in p.stderr


def test_resize_and_wait_timeout(session):
    run_script("tui.py", "start", "--name", session, "--", "sh", "-c", "echo ready; sleep 30")
    assert run_script("tui.py", "wait", "--name", session, "--text", "ready").returncode == 0
    assert run_script("tui.py", "resize", "--name", session, "--cols", "40", "--rows", "12").returncode == 0
    assert json.loads(run_script("tui.py", "status", "--name", session).stdout)["size"] == "40x12"
    p = run_script("tui.py", "wait", "--name", session, "--text", "never-appears", "--timeout", "0.5")
    assert p.returncode == 1 and "not found" in p.stderr
