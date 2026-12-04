#!/usr/bin/env python3
"""Render a captured terminal screen (text with ANSI colour codes) to SVG/PNG,
and check text contrast, so colour and readability bugs become visible.

Usage:
  ansi_render.py svg      SCREEN.ansi --out shot.svg [--png shot.png]
  ansi_render.py contrast SCREEN.ansi [--min 4.5] [--include-decor] [--json]

SCREEN.ansi is what `tui.py snap --ansi` writes (tmux capture-pane -e). The
renderer understands SGR codes: 16/256/24-bit colours, bold, dim, italic,
underline, reverse. Default colours (no explicit fg/bg) are --default-fg /
--default-bg (a typical dark terminal unless you say otherwise).

contrast: computes the WCAG 2.x contrast ratio of every visible character
against its own background and prints runs below --min (4.5 is the WCAG AA
level for normal text; below 3.0 is marked severe). Box-drawing and block
characters are skipped unless --include-decor, because dim borders are a
design choice, not text. Exit code 1 if any run is below --min.

PNG: tries rsvg-convert, then the cairosvg module, then a headless Chromium
(CHROME_BIN, or Playwright's browsers under ~/.cache/ms-playwright). If none is
available the SVG is still written and the reason is printed.
"""
from __future__ import annotations

import argparse
import glob
import html
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

CELL_W, CELL_H = 9, 18          # px per cell in the SVG; matches common 15px monospace
BASELINE = 14                   # text baseline offset inside a cell (explicit; renderers disagree on dominant-baseline)
FONT = "DejaVu Sans Mono, Menlo, Consolas, monospace"
SGR_RE = re.compile(r"\x1b\[([0-9;:]*)m")
OTHER_ESC_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-ln-z]|\x1b[()][A-Za-z0-9]|\x1b[=>]")  # every CSI except SGR (m)
DECOR_RANGES = [(0x2500, 0x259F), (0x2800, 0x28FF)]  # box drawing, blocks, braille

# xterm's standard 16-colour palette
BASE16 = ["#000000", "#cd0000", "#00cd00", "#cdcd00", "#0000ee", "#cd00cd", "#00cdcd", "#e5e5e5",
          "#7f7f7f", "#ff0000", "#00ff00", "#ffff00", "#5c5cff", "#ff00ff", "#00ffff", "#ffffff"]


def xterm256(n: int) -> str:
    if n < 16:
        return BASE16[n]
    if n < 232:
        n -= 16
        steps = [0, 95, 135, 175, 215, 255]
        return "#%02x%02x%02x" % (steps[n // 36], steps[(n // 6) % 6], steps[n % 6])
    v = 8 + (n - 232) * 10
    return "#%02x%02x%02x" % (v, v, v)


class Style:
    __slots__ = ("fg", "bg", "bold", "dim", "italic", "underline", "reverse")

    def __init__(self):
        self.reset()

    def reset(self):
        self.fg = self.bg = None
        self.bold = self.dim = self.italic = self.underline = self.reverse = False

    def copy(self) -> "Style":
        s = Style()
        for k in self.__slots__:
            setattr(s, k, getattr(self, k))
        return s

    def apply(self, params: str) -> None:
        codes = [int(p) if p.isdigit() else 0 for p in re.split(r"[;:]", params)] if params else [0]
        i = 0
        while i < len(codes):
            c = codes[i]
            if c == 0:
                self.reset()
            elif c == 1:
                self.bold = True
            elif c == 2:
                self.dim = True
            elif c == 3:
                self.italic = True
            elif c == 4:
                self.underline = True
            elif c == 7:
                self.reverse = True
            elif c == 22:
                self.bold = self.dim = False
            elif c == 23:
                self.italic = False
            elif c == 24:
                self.underline = False
            elif c == 27:
                self.reverse = False
            elif 30 <= c <= 37:
                self.fg = BASE16[c - 30]
            elif 90 <= c <= 97:
                self.fg = BASE16[c - 90 + 8]
            elif 40 <= c <= 47:
                self.bg = BASE16[c - 40]
            elif 100 <= c <= 107:
                self.bg = BASE16[c - 100 + 8]
            elif c == 39:
                self.fg = None
            elif c == 49:
                self.bg = None
            elif c in (38, 48) and i + 1 < len(codes):
                mode = codes[i + 1]
                if mode == 5 and i + 2 < len(codes):
                    col = xterm256(codes[i + 2])
                    i += 2
                elif mode == 2 and i + 4 < len(codes):
                    col = "#%02x%02x%02x" % tuple(max(0, min(255, v)) for v in codes[i + 2:i + 5])
                    i += 4
                else:
                    col = None
                    i += 1
                if c == 38:
                    self.fg = col
                else:
                    self.bg = col
            i += 1


def parse(text: str) -> list[list[tuple[str, Style]]]:
    """Return rows of (char, style) cells. Wide characters occupy two cells (second is '')."""
    rows: list[list[tuple[str, Style]]] = []
    style = Style()
    for line in text.split("\n"):
        line = OTHER_ESC_RE.sub("", line.replace("\r", ""))
        row: list[tuple[str, Style]] = []
        pos = 0
        for m in SGR_RE.finditer(line):
            for ch in line[pos:m.start()]:
                row.append((ch, style.copy()))
                if unicodedata.east_asian_width(ch) in ("W", "F"):
                    row.append(("", style.copy()))
            style.apply(m.group(1))
            pos = m.end()
        for ch in line[pos:]:
            row.append((ch, style.copy()))
            if unicodedata.east_asian_width(ch) in ("W", "F"):
                row.append(("", style.copy()))
        rows.append(row)
    while rows and not rows[-1]:
        rows.pop()
    return rows


def resolve(st: Style, dfg: str, dbg: str) -> tuple[str, str]:
    fg, bg = st.fg or dfg, st.bg or dbg
    if st.reverse:
        fg, bg = bg, fg
    return fg, bg


def luminance(hex_colour: str) -> float:
    r, g, b = (int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5))

    def lin(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contrast(a: str, b: str) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def blend(fg: str, bg: str, alpha: float) -> str:
    """Approximate 'dim' text as fg blended halfway into bg."""
    f = [int(fg[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(bg[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(x * alpha + y * (1 - alpha)) for x, y in zip(f, b))


def is_decor(ch: str) -> bool:
    return any(lo <= ord(ch) <= hi for lo, hi in DECOR_RANGES) if ch else True


def to_svg(rows, dfg: str, dbg: str) -> str:
    width = max((len(r) for r in rows), default=1)
    w, h = width * CELL_W, max(len(rows), 1) * CELL_H
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
           f'<rect width="100%" height="100%" fill="{dbg}"/>',
           f'<g font-family="{FONT}" font-size="15px" xml:space="preserve">']
    for y, row in enumerate(rows):
        for x, (ch, st) in enumerate(row):
            fg, bg = resolve(st, dfg, dbg)
            if bg != dbg:
                out.append(f'<rect x="{x * CELL_W}" y="{y * CELL_H}" width="{CELL_W + 0.5}" height="{CELL_H + 0.5}" fill="{bg}"/>')
        for x, (ch, st) in enumerate(row):
            if not ch or ch == " ":
                continue
            fg, bg = resolve(st, dfg, dbg)
            if st.dim:
                fg = blend(fg, bg, 0.5)
            attrs = f'fill="{fg}"' + (' font-weight="bold"' if st.bold else "") + \
                    (' font-style="italic"' if st.italic else "") + (' text-decoration="underline"' if st.underline else "")
            out.append(f'<text x="{x * CELL_W}" y="{y * CELL_H + BASELINE}" {attrs}>{html.escape(ch)}</text>')
    out.append("</g></svg>")
    return "\n".join(out)


def find_chrome() -> str | None:
    if os.environ.get("CHROME_BIN") and Path(os.environ["CHROME_BIN"]).exists():
        return os.environ["CHROME_BIN"]
    pats = ["~/.cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-*/chrome-headless-shell",
            "~/.cache/ms-playwright/chromium-*/chrome-linux*/chrome",
            "~/Library/Caches/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-*/chrome-headless-shell"]
    for p in pats:
        hits = sorted(glob.glob(os.path.expanduser(p)))
        if hits:
            return hits[-1]
    for name in ("chromium", "chromium-browser", "google-chrome", "chrome-headless-shell"):
        if shutil.which(name):
            return shutil.which(name)
    return None


def to_png(svg_path: Path, png_path: Path, width: int, height: int) -> str:
    if shutil.which("rsvg-convert"):
        r = subprocess.run(["rsvg-convert", "-o", str(png_path), str(svg_path)], capture_output=True)
        if r.returncode == 0:
            return "rsvg-convert"
    try:
        import cairosvg  # type: ignore
        cairosvg.svg2png(url=str(svg_path), write_to=str(png_path))
        return "cairosvg"
    except Exception:
        pass
    chrome = find_chrome()
    if chrome:
        r = subprocess.run([chrome, "--headless", "--no-sandbox", "--hide-scrollbars", f"--screenshot={png_path}",
                            f"--window-size={width},{height}", svg_path.resolve().as_uri()],
                           capture_output=True, timeout=60)
        if r.returncode == 0 and png_path.exists():
            return f"chromium ({chrome})"
    return ""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["svg", "contrast"])
    ap.add_argument("screen", help="file captured with tui.py snap --ansi")
    ap.add_argument("--out", help="SVG output path (svg mode)")
    ap.add_argument("--png", help="also write a PNG here (svg mode)")
    ap.add_argument("--default-fg", default="#d0d0d0")
    ap.add_argument("--default-bg", default="#000000")
    ap.add_argument("--min", type=float, default=4.5, help="minimum contrast ratio (WCAG AA normal text = 4.5)")
    ap.add_argument("--include-decor", action="store_true", help="also check box-drawing/block characters")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--region", help="only check ROW1-ROW2[,COL1-COL2] (1-based, inclusive), e.g. the open dialog; "
                                     "text behind a modal is often dimmed on purpose")
    a = ap.parse_args()

    try:
        rows = parse(Path(a.screen).read_text(errors="replace"))
    except FileNotFoundError:
        print(f"ansi_render.py: no such file: {a.screen}", file=sys.stderr)
        return 2

    if a.mode == "svg":
        if not a.out:
            print("ansi_render.py svg: --out is required", file=sys.stderr)
            return 2
        svg = to_svg(rows, a.default_fg, a.default_bg)
        Path(a.out).write_text(svg)
        msg = {"svg": a.out}
        if a.png:
            width = max((len(r) for r in rows), default=1) * CELL_W
            used = to_png(Path(a.out), Path(a.png), width, max(len(rows), 1) * CELL_H)
            msg["png"] = a.png if used else None
            msg["png_tool"] = used or "none found (install librsvg2-bin or cairosvg, or set CHROME_BIN)"
        print(json.dumps(msg))
        return 0

    r1, r2, c1, c2 = 1, 10**6, 1, 10**6
    if a.region:
        try:
            parts = a.region.split(",")
            r1, r2 = (int(v) for v in parts[0].split("-"))
            if len(parts) > 1:
                c1, c2 = (int(v) for v in parts[1].split("-"))
        except ValueError:
            print("ansi_render.py: --region must look like 5-20 or 5-20,10-90", file=sys.stderr)
            return 2
    runs = []
    for y, row in enumerate(rows):
        if not r1 <= y + 1 <= r2:
            continue
        row = [(ch, st) if c1 <= i + 1 <= c2 else (" ", Style()) for i, (ch, st) in enumerate(row)]
        cur = None
        for x, (ch, st) in enumerate(row + [(" ", Style())]):
            bad = None
            if ch and ch.strip() and (a.include_decor or not is_decor(ch)):
                fg, bg = resolve(st, a.default_fg, a.default_bg)
                if st.dim:
                    fg = blend(fg, bg, 0.5)
                ratio = contrast(fg, bg)
                if ratio < a.min:
                    bad = (fg, bg, ratio)
            if bad and cur and cur["fg"] == bad[0] and cur["bg"] == bad[1]:
                cur["text"] += ch
            elif bad:
                if cur:
                    runs.append(cur)
                cur = {"row": y + 1, "col": x + 1, "text": ch, "fg": bad[0], "bg": bad[1], "ratio": round(bad[2], 2)}
            elif ch == "" and cur:
                pass  # second cell of a wide character (CJK, emoji): part of the run already open
            elif ch == " " and cur:
                cur["text"] += ch  # keep words in one run across spaces
            else:
                if cur:
                    runs.append(cur)
                cur = None
        if cur:  # a run that reaches the end of the line
            runs.append(cur)
    for r in runs:
        r["text"] = r["text"].rstrip()
        r["severity"] = "severe (< 3.0)" if r["ratio"] < 3.0 else f"below {a.min}"
    runs = [r for r in runs if r["text"]]
    if a.json:
        print(json.dumps({"min": a.min, "low_contrast_runs": runs}, indent=2))
    else:
        if not runs:
            print(f"contrast: no text below {a.min}:1")
        for r in runs:
            print(f"row {r['row']:>3} col {r['col']:>3}  {r['ratio']:>5}:1  fg {r['fg']} on bg {r['bg']}  {r['severity']}  {r['text'][:60]!r}")
    return 1 if runs else 0


if __name__ == "__main__":
    sys.exit(main())
