#!/usr/bin/env python3
"""Find (and with --fix, remove) credentials in QA output before anyone sees it.

Usage:
  secret_scan.py DIR [DIR ...] --config .qa/config.yaml [--env NAME ...] [--fix]

Secret values are read from the environment variables named in the config
(every `*_env` key inside `accounts`, e.g. password_env: QA_USER_PASSWORD, and
the top-level list `extra_secret_env`) plus any --env NAME given. Values are never printed. Account identifiers
(email_env / username_env) are not treated as secrets, because test account
emails are needed in repro steps; add --include-identifiers to redact them too.

What it looks for, in every file (including inside .zip files such as
Playwright traces):
  - each secret as raw text, URL-encoded, JSON-escaped, HTML-escaped, base64
  - "user:password" base64 pairs (HTTP Basic auth) for each configured account
  - generic token shapes: JWTs, Bearer tokens, private keys, AWS/GitHub/Slack/
    sk- keys, and password=/token=/api_key= query or form values

With --fix:
  - text files: matches are replaced with [REDACTED]
  - binary files and archives with a match: deleted (they cannot be redacted
    safely), and listed in the output
Images are scanned as bytes only; text drawn inside a screenshot cannot be
detected, which is why the skill masks fields before taking screenshots.

Exit codes: 0 clean (or everything fixed), 1 secrets remain, 2 could not
check properly (a secret variable is unset, or a path does not exist).
Output: one JSON summary on stdout.
"""
from __future__ import annotations

import argparse
import base64
import html
import io
import json
import os
import re
import sys
import urllib.parse
import zipfile
from pathlib import Path

MIN_SECRET_LEN = 6  # shorter values would redact ordinary words; flagged as a warning instead
REDACTION = "[REDACTED]"
BINARY_SNIFF_BYTES = 8192  # a NUL byte in the first 8 KiB means "treat as binary"

GENERIC_PATTERNS = {
    "jwt": r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}",
    "bearer_token": r"(?i)bearer\s+[A-Za-z0-9._~+/=-]{20,}",
    "private_key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "aws_access_key_id": r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",
    "github_token": r"\bgh[pousr]_[A-Za-z0-9]{30,}\b",
    "slack_token": r"\bxox[abposr]-[A-Za-z0-9-]{10,}\b",
    "sk_key": r"\bsk-[A-Za-z0-9_-]{20,}\b",
    # password=..., token: ..., and JSON/YAML style "password": "..." (group 1 is kept, group 2 is the value)
    "credential_param": r"(?i)(\b(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key)[\"']?\s*[=:]\s*[\"']?)"
                        r"(?!\[REDACTED\])([^\s&\"'<>,;]{6,})",
}


IDENTIFIER_KEYS = ("email_env", "username_env", "user_env")


def load_config_env_names(path: Path, include_identifiers: bool) -> tuple[list[str], list[tuple[str, str]]]:
    """Return (secret env var names, (user_env, password_env) pairs) from the config.

    Secret names come from every `*_env` key inside `accounts` entries
    (password_env, totp_secret_env, ...) and from the top-level list
    `extra_secret_env`. Other `*_env` keys, such as target.home_env, are
    settings, not secrets, and are ignored.
    """
    try:
        import yaml  # type: ignore
    except ImportError:
        sys.exit("secret_scan.py: PyYAML is needed to read the config (pip install pyyaml), or pass --env NAME instead")
    try:
        data = yaml.safe_load(path.read_text()) or {}
    except FileNotFoundError:
        sys.exit(f"secret_scan.py: config not found: {path}")
    names: list[str] = []
    pairs: list[tuple[str, str]] = []
    for acct in data.get("accounts") or []:
        if not isinstance(acct, dict):
            continue
        for k, v in acct.items():
            if isinstance(k, str) and k.endswith("_env") and isinstance(v, str):
                if include_identifiers or k not in IDENTIFIER_KEYS:
                    names.append(v)
        user = acct.get("username_env") or acct.get("email_env")
        pw = acct.get("password_env")
        if isinstance(user, str) and isinstance(pw, str):
            pairs.append((user, pw))
    names += [n for n in (data.get("extra_secret_env") or []) if isinstance(n, str)]
    return names, pairs


def variants(value: str) -> set[str]:
    out = {value,
           urllib.parse.quote(value, safe=""),
           urllib.parse.quote_plus(value),
           json.dumps(value)[1:-1],
           html.escape(value)}
    raw = value.encode()
    for enc in (base64.b64encode, base64.urlsafe_b64encode):
        b = enc(raw).decode()
        out.add(b)
        out.add(b.rstrip("="))
    return {v for v in out if v}


def is_binary(data: bytes) -> bool:
    return b"\x00" in data[:BINARY_SNIFF_BYTES]


def scan_text(text: str, secret_patterns: list[tuple[str, re.Pattern]]) -> list[tuple[str, int]]:
    hits = []
    for label, pat in secret_patterns:
        n = len(pat.findall(text))
        if n:
            hits.append((label, n))
    return hits


def redact_text(text: str, secret_patterns: list[tuple[str, re.Pattern]]) -> str:
    for label, pat in secret_patterns:
        if label == "generic:credential_param":
            # keep the parameter name, separator and quoting (so JSON stays valid), drop only the value
            text = pat.sub(lambda m: m.group(1) + REDACTION, text)
        else:
            text = pat.sub(REDACTION, text)
    return text


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dirs", nargs="+", help="directories (or files) to scan")
    ap.add_argument("--config", help="QA config whose *_env keys name the secret variables")
    ap.add_argument("--env", action="append", default=[], help="extra env var NAME holding a secret (repeatable)")
    ap.add_argument("--fix", action="store_true", help="redact text files, delete binaries/archives with hits")
    ap.add_argument("--no-generic", action="store_true", help="skip generic token patterns")
    ap.add_argument("--include-identifiers", action="store_true", help="also redact account emails/usernames")
    ap.add_argument("--allow-missing", action="store_true",
                    help="do not fail when a configured secret variable is unset")
    a = ap.parse_args()

    names, pairs = (load_config_env_names(Path(a.config), a.include_identifiers) if a.config else ([], []))
    names = sorted(set(names + a.env))
    warnings, missing = [], []
    literals: list[tuple[str, str]] = []
    for name in names:
        val = os.environ.get(name)
        if val is None:
            missing.append(name)
            continue
        if len(val) < MIN_SECRET_LEN:
            warnings.append(f"{name} is shorter than {MIN_SECRET_LEN} characters and was not scanned (too likely to match normal text)")
            continue
        literals += [(f"secret:{name}", v) for v in variants(val)]
    for user_env, pw_env in pairs:
        u, p = os.environ.get(user_env), os.environ.get(pw_env)
        if u and p:
            literals += [(f"basic_auth:{pw_env}", v) for v in variants(f"{u}:{p}") - {f"{u}:{p}"} if len(v) >= 12]
    # Longest first, so a long match (e.g. base64 of "user:password") is
    # replaced whole before a shorter overlapping one can split it.
    literals.sort(key=lambda lv: len(lv[1]), reverse=True)
    secret_patterns: list[tuple[str, re.Pattern]] = [(label, re.compile(re.escape(v))) for label, v in literals]
    if not a.no_generic:
        secret_patterns += [(f"generic:{k}", re.compile(v)) for k, v in GENERIC_PATTERNS.items()]
    if not secret_patterns:
        print(json.dumps({"error": "nothing to scan for: no secret env vars set and generic patterns disabled",
                          "missing_env": missing}))
        return 2

    results, remaining, fixed, deleted, scanned = [], 0, 0, [], 0
    files: list[Path] = []
    missing_paths: list[str] = []
    for d in a.dirs:
        p = Path(d)
        if p.is_file():
            files.append(p)
        elif p.is_dir():
            files += [f for f in p.rglob("*") if f.is_file() and not f.is_symlink()]
        else:
            warnings.append(f"not found: {d}")
            missing_paths.append(d)

    for f in sorted(files):
        scanned += 1
        try:
            data = f.read_bytes()
        except OSError as e:
            warnings.append(f"could not read {f}: {e}")
            continue
        hits: list[tuple[str, int]] = []
        kind = "text"
        if zipfile.is_zipfile(io.BytesIO(data)):
            kind = "archive"
            try:
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    for member in z.namelist():
                        try:
                            content = z.read(member).decode("utf-8", errors="ignore")
                        except Exception:
                            continue
                        hits += [(f"{label} (in {member})", n) for label, n in scan_text(content, secret_patterns)]
            except zipfile.BadZipFile:
                kind = "binary"
        if kind != "archive":
            if is_binary(data):
                kind = "binary"
            text = data.decode("utf-8", errors="ignore")
            hits += scan_text(text, secret_patterns)
        if not hits:
            continue
        entry = {"file": str(f), "type": kind, "hits": [{"what": l, "count": n} for l, n in hits]}
        if a.fix:
            if kind == "text":
                f.write_text(redact_text(data.decode("utf-8", errors="replace"), secret_patterns))
                entry["action"] = "redacted"
                fixed += 1
            else:
                f.unlink()
                entry["action"] = "deleted (binary/archive cannot be redacted safely)"
                deleted.append(str(f))
        else:
            entry["action"] = "none (run with --fix)"
            remaining += 1
        results.append(entry)

    summary = {
        "files_scanned": scanned,
        "files_with_secrets": len(results),
        "redacted": fixed,
        "deleted": deleted,
        "remaining": remaining,
        "secret_vars_checked": [n for n in names if n not in missing],
        "secret_vars_missing": missing,
        "warnings": warnings,
        "findings": results,
        "note": "Text drawn inside images is not detectable; mask fields before screenshots.",
    }
    incomplete = bool(missing and not a.allow_missing) or bool(missing_paths)
    if incomplete:
        problems = []
        if missing and not a.allow_missing:
            problems.append("unset secret variables " + ", ".join(missing) + " (load them and re-run)")
        if missing_paths:
            problems.append("paths that do not exist: " + ", ".join(missing_paths)
                            + " (leave out a folder the run never created, such as .qa/regression)")
        summary["error"] = "scan incomplete: " + "; ".join(problems)
    print(json.dumps(summary, indent=2))
    if remaining:
        return 1
    return 2 if incomplete else 0


if __name__ == "__main__":
    sys.exit(main())
