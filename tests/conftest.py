"""Shared helpers for the script tests. Run with: python3 -m pytest tests"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"


def run_script(name: str, *args: str, cwd: Path | None = None, env: dict | None = None,
               input: str | None = None) -> subprocess.CompletedProcess:
    """Run scripts/<name> with the current Python and return the finished process."""
    full_env = {k: v for k, v in os.environ.items() if not k.startswith("QA_")}
    full_env.update(env or {})
    return subprocess.run([sys.executable, str(SCRIPTS / name), *map(str, args)], cwd=cwd, env=full_env,
                          capture_output=True, text=True, timeout=120, input=input)


def write_yaml(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


DEFAULT_RISK = "R1,Tasks,The main task flow loses or corrupts data,2,3,"
DEFAULT_SMOKE = {"passed": True, "notes": "home page loads; existing_user logs in"}


def make_run(tmp_path: Path, findings: list[dict], coverage: list[str], independence: str | None = "full",
             evidence: list[str] = ("evidence/qa-001.png",), extra_run: dict | None = None,
             risks: list[str] | None = None) -> Path:
    """Create a minimal run directory like preflight.py would, with the given findings and coverage rows.

    run.json records a passed smoke test unless extra_run overrides "smoke". With risks=None, risks.csv holds
    one high risk (R1) and a passing coverage row linked to it is added, so tests about other things stay valid;
    pass risks=[...] (CSV rows) to write exactly those risks and link them yourself in the coverage rows.
    """
    run = tmp_path / ".qa" / "runs" / "20260101-0000-abcd"
    (run / "evidence").mkdir(parents=True)
    (run / "logs").mkdir()
    for e in evidence:
        (run / e).write_text("evidence")
    info = {"run_id": run.name, "independence": independence, "depth": "standard",
            "git": {"sha": "0123456789abcdef"}, "smoke": DEFAULT_SMOKE, **(extra_run or {})}
    (run / "run.json").write_text(json.dumps(info))
    (run / "findings.jsonl").write_text("".join(json.dumps(f) + "\n" for f in findings))
    if risks is None:
        risks = [DEFAULT_RISK]
        coverage = [*coverage, "Tasks,create edit delete a task end to end,pass,,,R1"]
    (run / "risks.csv").write_text("id,area,risk,likelihood,impact,note\n" + "".join(r + "\n" for r in risks))
    (run / "coverage.csv").write_text("area,check,result,finding_ids,note,risk_ids,case_ids\n"
                                      + "".join(r + "\n" for r in coverage))
    (run / "persona_goals.csv").write_text("persona,goal,result,steps,dead_ends,backtracks,steps_to_first_value,notes\n")
    (run / "logs" / "actions.jsonl").write_text("")
    return run


def finding(**over) -> dict:
    base = {"id": "QA-001", "title": "Deleted task still counted", "severity": "medium", "status": "confirmed",
            "kind": "functional", "source": "coverage", "where": "Dashboard", "steps": ["Log in", "Delete a task"],
            "expected": "Count goes down", "actual": "Count stays the same", "evidence": ["evidence/qa-001.png"],
            "repro": "2/2", "verifiers": 1,
            "oracle": "Consistency with the product itself: the Tasks page lists one task fewer"}
    base.update(over)
    return base


@pytest.fixture
def tmp_project(tmp_path: Path) -> Path:
    (tmp_path / ".qa").mkdir()
    return tmp_path
