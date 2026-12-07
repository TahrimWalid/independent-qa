#!/usr/bin/env python3
"""Check that a built package contains what the source says it should, before
anyone installs it.

Usage:
  package_check.py python ARTIFACT.whl|ARTIFACT.tar.gz --src SRC_PACKAGE_DIR [--json]
  package_check.py npm    ARTIFACT.tgz --src PROJECT_DIR [--json]

python: compares every non-Python file under the source package directory
(templates, rule packs, data files, schemas...) with the wheel or sdist, and
reports files the source has but the package lacks. It also lists console
entry points, the version, and whether a licence file is included.

npm: checks that package.json's main, bin and exports targets and every
"files" pattern resolve to files inside the tarball, and reports the version.

This only finds files that are *missing*. Still install the package in a clean
environment and run it (references/packaging.md).
Exit codes: 0 nothing missing, 1 something missing, 2 usage error.
"""
from __future__ import annotations

import argparse
import configparser
import fnmatch
import json
import sys
import tarfile
import zipfile
from pathlib import Path, PurePosixPath

IGNORE_DIRS = {"__pycache__", ".pytest_cache", ".mypy_cache", "node_modules", ".git"}
IGNORE_SUFFIXES = {".pyc", ".pyo", ".py", ".pyi"}
IGNORE_NAMES = {".DS_Store", ".gitignore", ".gitkeep"}


def members(artifact: Path) -> list[str]:
    if zipfile.is_zipfile(artifact):
        with zipfile.ZipFile(artifact) as z:
            return z.namelist()
    if tarfile.is_tarfile(artifact):
        with tarfile.open(artifact) as t:
            return [m.name for m in t.getmembers() if m.isfile()]
    sys.exit(f"package_check.py: {artifact} is not a zip/wheel or tar archive")


def read_member(artifact: Path, suffix: str) -> str | None:
    if zipfile.is_zipfile(artifact):
        with zipfile.ZipFile(artifact) as z:
            for n in z.namelist():
                if n.endswith(suffix):
                    return z.read(n).decode("utf-8", "replace")
    else:
        with tarfile.open(artifact) as t:
            for m in t.getmembers():
                if m.name.endswith(suffix) and m.isfile():
                    f = t.extractfile(m)
                    return f.read().decode("utf-8", "replace") if f else None
    return None


def console_scripts(text: str) -> list[str]:
    cp = configparser.ConfigParser()
    try:
        cp.read_string(text)
    except configparser.Error:
        return []
    return [f"{k} = {v}" for k, v in cp.items("console_scripts")] if cp.has_section("console_scripts") else []


def check_python(artifact: Path, src: Path) -> dict:
    pkg = src.name
    names = members(artifact)
    # Map archive paths to paths relative to the package root (wheel: pkg/...; sdist: proj-x/src/pkg/...)
    inside = set()
    for n in names:
        parts = PurePosixPath(n).parts
        if pkg in parts:
            inside.add(str(PurePosixPath(*parts[parts.index(pkg) + 1:])))
    expected = []
    for f in sorted(src.rglob("*")):
        if not f.is_file() or f.name in IGNORE_NAMES or f.suffix in IGNORE_SUFFIXES:
            continue
        if any(part in IGNORE_DIRS for part in f.relative_to(src).parts):
            continue
        expected.append(str(f.relative_to(src).as_posix()))
    missing = [e for e in expected if e not in inside]
    entry_points = read_member(artifact, ".dist-info/entry_points.txt") or ""
    metadata = read_member(artifact, ".dist-info/METADATA") or read_member(artifact, "PKG-INFO") or ""
    version = next((l.split(":", 1)[1].strip() for l in metadata.splitlines() if l.startswith("Version:")), None)
    licence = [n for n in names if PurePosixPath(n).name.upper().startswith(("LICENSE", "LICENCE", "COPYING"))]
    return {"artifact": str(artifact), "package": pkg, "version": version,
            "data_files_in_source": len(expected), "missing_from_package": missing,
            "console_scripts": console_scripts(entry_points),
            "licence_files": licence[:10], "size_bytes": artifact.stat().st_size}


def norm(p: str) -> str:
    """'./bin/cli.js' -> 'bin/cli.js'. Only a leading './' is removed, so dot-files and dot-folders keep their names."""
    while p.startswith("./"):
        p = p[2:]
    return p if p.startswith("../") else str(PurePosixPath(p))


def check_npm(artifact: Path, project: Path) -> dict:
    pj = (project if project.is_dir() else project.parent) / "package.json"
    if not pj.is_file():
        sys.exit(f"package_check.py: no package.json in {pj.parent}; --src must be the npm project folder")
    try:
        pkg = json.loads(pj.read_text())
    except json.JSONDecodeError as e:
        sys.exit(f"package_check.py: {pj} is not valid JSON ({e})")
    names = [n[len("package/"):] if n.startswith("package/") else n for n in members(artifact)]
    present = set(names)
    targets: list[str] = []
    for key in ("main", "module", "types"):
        if isinstance(pkg.get(key), str):
            targets.append(pkg[key])
    bins = pkg.get("bin")
    targets += [bins] if isinstance(bins, str) else [v for v in (bins or {}).values() if isinstance(v, str)]

    def walk_exports(e):
        if isinstance(e, str):
            targets.append(e)
        elif isinstance(e, dict):
            for v in e.values():
                walk_exports(v)
    walk_exports(pkg.get("exports"))
    missing = sorted({t for t in targets if "*" not in t and norm(t) not in present})
    unmatched = [pat for pat in pkg.get("files") or [] if isinstance(pat, str)
                 and not any(fnmatch.fnmatch(n, norm(pat)) or n.startswith(norm(pat).rstrip("/") + "/") or n == norm(pat) for n in present)]
    return {"artifact": str(artifact), "name": pkg.get("name"), "version": pkg.get("version"),
            "missing_entry_targets": missing, "files_patterns_matching_nothing": unmatched,
            "file_count": len(present), "size_bytes": artifact.stat().st_size}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("kind", choices=["python", "npm"])
    ap.add_argument("artifact")
    ap.add_argument("--src", required=True)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    artifact, src = Path(a.artifact), Path(a.src)
    if not artifact.is_file() or not src.exists():
        print("package_check.py: artifact or --src path does not exist", file=sys.stderr)
        return 2
    if a.kind == "python" and not src.is_dir():
        print("package_check.py: for python, --src must be the package folder (e.g. src/mypkg)", file=sys.stderr)
        return 2
    result = check_python(artifact, src) if a.kind == "python" else check_npm(artifact, src)
    missing = result.get("missing_from_package") or result.get("missing_entry_targets") or result.get("files_patterns_matching_nothing")
    if a.json:
        print(json.dumps(result, indent=2))
    else:
        for k, v in result.items():
            if isinstance(v, list):
                print(f"{k}: {len(v)}" + ("" if not v else "\n  - " + "\n  - ".join(map(str, v[:50]))))
            else:
                print(f"{k}: {v}")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
