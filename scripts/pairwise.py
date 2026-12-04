#!/usr/bin/env python3
"""Generate a small test matrix that covers every pair of factor values (all-pairs).

Usage:
  pairwise.py FACTORS.yaml|FACTORS.json [--out matrix.csv] [--format csv|md|json] [--seed N]
  pairwise.py --factor browser=chromium,firefox,webkit --factor role=user,admin [--exclude browser=webkit,role=admin]

FACTORS file:
  factors:                         # name -> list of values (order is kept)
    browser: [chromium, firefox, webkit]
    viewport: ["1440x900", "390x844"]
    role: [logged_out, user, admin]
  exclude:                         # optional: combinations that cannot happen together
    - {browser: webkit, role: admin}

Most interaction bugs need one factor, or two factors together, to show up.
Covering every pair of values finds them with far fewer runs than covering every
combination: 3 x 3 x 3 x 3 = 81 combinations, but all pairs fit in about 9-11 rows.
Use every combination instead where three-way interactions are a known risk
(for example money calculations with several modifiers).

The output is the same for the same input and --seed. A summary (rows, all
combinations, pairs covered, impossible pairs) goes to stderr.
Exit codes: 0 ok, 2 usage error.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import random
import sys
from math import prod
from pathlib import Path

CANDIDATES = 40  # candidate rows tried per step; more = smaller matrix, slower

Pair = tuple[int, int, int, int]  # (factor i, value index, factor j, value index) with i < j


def load(path: Path) -> dict:
    text = path.read_text()
    if path.suffix.lower() == ".json":
        return json.loads(text)
    try:
        import yaml  # type: ignore
    except ImportError:
        sys.exit("pairwise.py: PyYAML is needed for YAML input (pip install pyyaml), or use a .json file")
    return yaml.safe_load(text) or {}


def parse_assignments(text: str, what: str) -> dict[str, str]:
    out = {}
    for part in text.split(","):
        if "=" not in part:
            raise ValueError(f"{what} must look like name=value,name=value; got {text!r}")
        k, v = part.split("=", 1)
        out[k.strip()] = v.strip()
    return out


class Matrix:
    def __init__(self, factors: dict[str, list[str]], exclude: list[dict[str, str]]):
        self.names = list(factors)
        self.values = [list(factors[n]) for n in self.names]
        index = {n: i for i, n in enumerate(self.names)}
        # Rules as {factor index: value index}; a row breaks a rule when every key in it matches.
        self.rules: list[dict[int, int]] = []
        for rule in exclude:
            r = {}
            for k, v in rule.items():
                if k not in index:
                    raise ValueError(f"exclude names an unknown factor {k!r}")
                if v not in self.values[index[k]]:
                    raise ValueError(f"exclude names an unknown value {v!r} for factor {k!r}")
                r[index[k]] = self.values[index[k]].index(v)
            if r:
                self.rules.append(r)

    def breaks_rule(self, row: dict[int, int]) -> bool:
        return any(all(row.get(f) == v for f, v in rule.items()) for rule in self.rules)

    @staticmethod
    def key(f: int, v: int, g: int, w: int) -> Pair:
        return (f, v, g, w) if f < g else (g, w, f, v)

    def pairs_of(self, row: dict[int, int]) -> set[Pair]:
        fs = sorted(row)
        return {(a, row[a], b, row[b]) for i, a in enumerate(fs) for b in fs[i + 1:]}

    def complete(self, row: dict[int, int]) -> dict[int, int] | None:
        """Depth-first search for any valid full row that extends `row`."""
        missing = [f for f in range(len(self.names)) if f not in row]
        if not missing:
            return dict(row)
        f = missing[0]
        for v in range(len(self.values[f])):
            row[f] = v
            if not self.breaks_rule(row):
                done = self.complete(row)
                if done:
                    del row[f]
                    return done
            del row[f]
        return None

    def candidate(self, start: Pair, uncovered: set[Pair], rng: random.Random, shuffle: bool) -> dict[int, int] | None:
        i, a, j, b = start
        row = {i: a, j: b}
        if self.breaks_rule(row):
            return None
        others = [f for f in range(len(self.names)) if f not in row]
        if shuffle:
            rng.shuffle(others)
        for f in others:
            order = list(range(len(self.values[f])))
            if shuffle:
                rng.shuffle(order)
            best_v, best_gain = None, -1
            for v in order:
                row[f] = v
                if not self.breaks_rule(row):
                    gain = sum(1 for g in row if g != f and self.key(f, v, g, row[g]) in uncovered)
                    if gain > best_gain:
                        best_v, best_gain = v, gain
                del row[f]
            if best_v is None:
                return None
            row[f] = best_v
        return row if not self.breaks_rule(row) else None

    def generate(self, seed: int) -> tuple[list[dict[int, int]], list[Pair]]:
        n = len(self.names)
        if n == 1:
            rows = [{0: v} for v in range(len(self.values[0])) if not self.breaks_rule({0: v})]
            return rows, []
        rng = random.Random(seed)
        uncovered: set[Pair] = set()
        impossible: list[Pair] = []
        for i in range(n):
            for j in range(i + 1, n):
                for a in range(len(self.values[i])):
                    for b in range(len(self.values[j])):
                        if self.breaks_rule({i: a, j: b}):
                            impossible.append((i, a, j, b))
                        else:
                            uncovered.add((i, a, j, b))
        rows: list[dict[int, int]] = []
        while uncovered:
            ordered = sorted(uncovered)
            best, best_gain = None, 0
            for attempt in range(CANDIDATES):
                start = ordered[0] if attempt == 0 else ordered[rng.randrange(len(ordered))]
                row = self.candidate(start, uncovered, rng, shuffle=attempt > 0)
                if row is None:
                    continue
                gain = len(self.pairs_of(row) & uncovered)
                if gain > best_gain:
                    best, best_gain = row, gain
            if best is None:
                # Greedy rows all hit exclusions: search for any valid row holding the first uncovered pair.
                i, a, j, b = ordered[0]
                best = self.complete({i: a, j: b})
                if best is None:
                    impossible.append(ordered[0])
                    uncovered.discard(ordered[0])
                    continue
            rows.append(best)
            uncovered -= self.pairs_of(best)
        return rows, sorted(impossible)


def render(names: list[str], rows: list[list[str]], fmt: str) -> str:
    if fmt == "json":
        return json.dumps([dict(zip(names, r)) for r in rows], indent=2) + "\n"
    if fmt == "md":
        lines = ["| # | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
        lines += [f"| {n} | " + " | ".join(r) + " |" for n, r in enumerate(rows, 1)]
        return "\n".join(lines) + "\n"
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(names)
    w.writerows(rows)
    return buf.getvalue()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", nargs="?", help="YAML or JSON file with `factors` (and optional `exclude`)")
    ap.add_argument("--factor", action="append", default=[], help="name=value1,value2,... (repeatable)")
    ap.add_argument("--exclude", action="append", default=[], help="name=value,name=value that cannot occur together")
    ap.add_argument("--format", choices=["csv", "md", "json"], default="csv")
    ap.add_argument("--out", help="write the matrix here instead of stdout")
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()

    factors: dict[str, list[str]] = {}
    exclude: list[dict[str, str]] = []
    if a.file:
        data = load(Path(a.file))
        if not isinstance(data, dict) or not isinstance(data.get("factors"), dict):
            print("pairwise.py: the file needs a `factors:` mapping of name -> list of values", file=sys.stderr)
            return 2
        for k, v in data["factors"].items():
            if not isinstance(v, list):
                print(f"pairwise.py: factor {k!r} must be a list of values", file=sys.stderr)
                return 2
            factors[str(k)] = [str(x) for x in v]
        for rule in data.get("exclude") or []:
            if not isinstance(rule, dict):
                print("pairwise.py: each exclude entry must be a mapping like {browser: webkit, role: admin}", file=sys.stderr)
                return 2
            exclude.append({str(k): str(v) for k, v in rule.items()})
    for spec in a.factor:
        if "=" not in spec:
            print(f"pairwise.py: --factor must look like name=v1,v2; got {spec!r}", file=sys.stderr)
            return 2
        name, vals = spec.split("=", 1)
        factors[name.strip()] = [v.strip() for v in vals.split(",") if v.strip()]

    if not factors:
        print("pairwise.py: give a factors file or at least one --factor", file=sys.stderr)
        return 2
    for name, vals in factors.items():
        if not vals:
            print(f"pairwise.py: factor {name!r} has no values", file=sys.stderr)
            return 2
        if len(set(vals)) != len(vals):
            print(f"pairwise.py: factor {name!r} lists a value twice", file=sys.stderr)
            return 2

    try:
        exclude += [parse_assignments(e, "--exclude") for e in a.exclude]
        m = Matrix(factors, exclude)
    except ValueError as e:
        print(f"pairwise.py: {e}", file=sys.stderr)
        return 2
    rows, impossible = m.generate(a.seed)
    table = [[m.values[f][row[f]] for f in range(len(m.names))] for row in rows]
    text = render(m.names, table, a.format)
    if a.out:
        Path(a.out).write_text(text)
    else:
        sys.stdout.write(text)

    total = prod(len(v) for v in m.values)
    covered = len(set().union(*(m.pairs_of(r) for r in rows))) if rows else 0
    note = f"pairwise.py: {len(rows)} rows instead of {total} combinations; {covered} value pairs covered"
    if impossible:
        shown = [f"{m.names[i]}={m.values[i][x]} + {m.names[j]}={m.values[j][y]}" for i, x, j, y in impossible[:20]]
        note += (f"; {len(impossible)} pair{'s' if len(impossible) != 1 else ''} impossible because of exclude: "
                 + "; ".join(shown) + (" ..." if len(impossible) > len(shown) else ""))
    print(note, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
