import csv
import io
import itertools
import json

from conftest import run_script, write_yaml


def rows_of(stdout: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO(stdout)))


def all_pairs_covered(rows: list[dict], factors: dict, impossible=()) -> bool:
    names = list(factors)
    seen = {(a, r[a], b, r[b]) for r in rows for a, b in itertools.combinations(names, 2)}
    for a, b in itertools.combinations(names, 2):
        for va in factors[a]:
            for vb in factors[b]:
                if (a, va, b, vb) not in seen and (a, va, b, vb) not in impossible:
                    return False
    return True


def test_covers_every_pair_with_far_fewer_rows(tmp_path):
    factors = {"browser": ["chromium", "firefox", "webkit"], "viewport": ["1440x900", "390x844"],
               "role": ["logged_out", "user", "admin"], "locale": ["en-US", "de-DE", "ar"]}
    f = write_yaml(tmp_path / "f.yaml", "factors:\n" + "".join(f"  {k}: {json.dumps(v)}\n" for k, v in factors.items()))
    p = run_script("pairwise.py", f)
    assert p.returncode == 0, p.stderr
    rows = rows_of(p.stdout)
    assert all_pairs_covered(rows, factors)
    assert 9 <= len(rows) <= 12  # 54 combinations; 9 is the minimum for two 3-value factors
    assert "instead of 54 combinations" in p.stderr


def test_exclusions_are_respected_and_reported(tmp_path):
    p = run_script("pairwise.py", "--factor", "browser=chromium,firefox,webkit", "--factor", "os=linux,mac,windows",
                   "--factor", "role=user,admin", "--exclude", "browser=webkit,os=windows",
                   "--exclude", "browser=webkit,os=linux")
    assert p.returncode == 0, p.stderr
    rows = rows_of(p.stdout)
    assert not any(r["browser"] == "webkit" and r["os"] in ("windows", "linux") for r in rows)
    impossible = {("browser", "webkit", "os", "windows"), ("browser", "webkit", "os", "linux")}
    assert all_pairs_covered(rows, {"browser": ["chromium", "firefox", "webkit"], "os": ["linux", "mac", "windows"],
                                    "role": ["user", "admin"]}, impossible)
    assert "2 pairs impossible" in p.stderr


def test_three_way_exclusion_never_appears(tmp_path):
    f = write_yaml(tmp_path / "f.yaml", """
factors: {a: [1, 2], b: [x, y], c: [p, q]}
exclude:
  - {a: 1, b: x, c: p}
""")
    p = run_script("pairwise.py", f, "--format", "json")
    assert p.returncode == 0, p.stderr
    rows = json.loads(p.stdout)
    assert {"a": "1", "b": "x", "c": "p"} not in rows
    assert all_pairs_covered(rows, {"a": ["1", "2"], "b": ["x", "y"], "c": ["p", "q"]})


def test_output_is_deterministic(tmp_path):
    args = ["--factor", "a=1,2,3,4", "--factor", "b=1,2,3", "--factor", "c=1,2,3", "--factor", "d=x,y"]
    assert run_script("pairwise.py", *args).stdout == run_script("pairwise.py", *args).stdout


def test_markdown_and_single_factor(tmp_path):
    p = run_script("pairwise.py", "--factor", "theme=light,dark", "--format", "md")
    assert p.returncode == 0
    assert p.stdout.splitlines()[0] == "| # | theme |"
    assert len(p.stdout.splitlines()) == 4


def test_usage_errors(tmp_path):
    assert run_script("pairwise.py").returncode == 2
    assert run_script("pairwise.py", "--factor", "a=1,1").returncode == 2
    p = run_script("pairwise.py", "--factor", "a=1,2", "--exclude", "zzz=1")
    assert p.returncode == 2 and "unknown factor" in p.stderr
    bad = write_yaml(tmp_path / "bad.yaml", "factors: [a, b]\n")
    assert run_script("pairwise.py", bad).returncode == 2
