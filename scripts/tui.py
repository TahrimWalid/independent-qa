#!/usr/bin/env python3
"""Drive a terminal (TUI or interactive CLI) app through tmux, for QA.

Each session runs on its own tmux socket with no user tmux.conf, so runs are
reproducible and never touch the user's own tmux sessions.

Subcommands (run `tui.py <cmd> -h` for options):
  start        launch an app in a detached, fixed-size terminal
  keys         send key names (Enter, Escape, Tab, Up, C-c, F1, q ...)
  type         send literal text, or a secret read from an env var (--from-env)
  wait         wait until a regex appears on screen (or disappears with --gone)
  wait-stable  wait until the screen stops changing
  snap         capture the screen as text (add --ansi to keep colours)
  resize       change the terminal size (tests SIGWINCH handling)
  status       JSON: alive, exit code, alternate screen, cursor, size
  stop         kill the session

Exit codes: 0 ok, 1 condition not met (timeout, not found), 2 usage/tmux error.
Requires tmux >= 3.0.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# Marker lines the wrapper prints after the app exits, so `status` can report
# the exit code and whether the app restored the terminal (echo/icanon on).
EXIT_MARK = "[iqa] exit="
STTY_MARK = "[iqa] stty="
POLL_SECONDS = 0.1  # screen polling interval; 100 ms keeps CPU low and latency fine


def sock(name: str) -> str:
    # One tmux server per session name: isolated from the user's tmux.
    return f"iqa-{name}"


def tmux(name: str, *args: str, check: bool = True,
         env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    if not shutil.which("tmux"):
        sys.exit("tui.py: tmux is not installed (apt install tmux / brew install tmux)")
    cmd = ["tmux", "-L", sock(name), "-f", "/dev/null", *args]
    proc = subprocess.run(cmd, capture_output=True, text=True,
                          env={**os.environ, **env} if env else None)
    if check and proc.returncode != 0:
        msg = proc.stderr.strip() or proc.stdout.strip()
        if any(s in msg for s in ("no server running", "can't find session", "error connecting to")):
            sys.exit(f"tui.py: no session named '{name}'. Start one with: tui.py start --name {name} -- <command>")
        sys.exit(f"tui.py: tmux {' '.join(args[:2])} failed: {msg}")
    return proc


def capture(name: str, ansi: bool = False, history: bool = False) -> str:
    args = ["capture-pane", "-p", "-t", name]
    if ansi:
        args += ["-e", "-N"]  # -N keeps trailing spaces, so background colours survive
    if history:
        args += ["-S", "-"]
    return tmux(name, *args).stdout


def fmt(name: str, spec: str) -> str:
    return tmux(name, "display-message", "-p", "-t", name, spec).stdout.strip()


def cmd_start(a: argparse.Namespace) -> int:
    if not a.command:
        sys.exit("tui.py start: give the app command after --, e.g. tui.py start --name s -- python -m myapp")
    if tmux(a.name, "has-session", "-t", a.name, check=False).returncode == 0:
        sys.exit(f"tui.py: session '{a.name}' already exists; stop it first (tui.py stop --name {a.name})")

    env: dict[str, str] = {}
    sandbox = None
    if a.isolate:
        # Fresh HOME and XDG dirs so the app cannot read or write the real user's config/data.
        base = Path(a.isolate).resolve() if a.isolate != "auto" else Path(tempfile.mkdtemp(prefix=f"iqa-{a.name}-"))
        sandbox = base
        for sub in ("home", "config", "data", "cache", "state", "tmp"):
            (base / sub).mkdir(parents=True, exist_ok=True)
        env.update(HOME=str(base / "home"), XDG_CONFIG_HOME=str(base / "config"),
                   XDG_DATA_HOME=str(base / "data"), XDG_CACHE_HOME=str(base / "cache"),
                   XDG_STATE_HOME=str(base / "state"), TMPDIR=str(base / "tmp"))
    for item in a.env or []:
        if "=" not in item:
            sys.exit(f"tui.py: --env expects NAME=VALUE, got '{item}'")
        k, v = item.split("=", 1)
        env[k] = v
    passed: dict[str, str] = {}
    for k in a.pass_env or []:
        # Pass a variable through by name. Its value reaches the app only through the
        # environment of the private tmux server (started below with it), never through
        # any command line, so it can't be read from the process list.
        if k not in os.environ:
            sys.exit(f"tui.py: --pass-env {k}: that variable is not set")
        passed[k] = os.environ[k]

    app = " ".join(shlex.quote(c) for c in a.command)
    # The wrapper records the exit code and terminal mode after the app exits,
    # then idles so the final screen stays readable.
    wrapper = (
        f"{app}; ec=$?; printf '\\n{EXIT_MARK}%s\\n' \"$ec\"; "
        f"printf '{STTY_MARK}%s\\n' \"$(stty -a 2>/dev/null | tr ' ;' '\\n\\n' | grep -E '^-?(echo|icanon)$' | tr '\\n' ' ')\"; "
        "sleep 2147483647"
    )
    # Start a placeholder, set options, then respawn with the real app, so the
    # terminal type and size apply to the app's very first frame.
    # tmux (>= 3.2) takes PATH from the *client* that creates or respawns a
    # pane and ignores `-e PATH=...`, so the client calls below run with the
    # app's environment as well as passing `-e`.
    tmux(a.name, "new-session", "-d", "-s", a.name, "-x", str(a.cols), "-y", str(a.rows),
         "sleep 2147483647", env={**env, **passed, "TERM": a.term})
    tmux(a.name, "set-option", "-t", a.name, "default-terminal", a.term)
    tmux(a.name, "set-option", "-t", a.name, "history-limit", "50000")
    tmux(a.name, "set-option", "-t", a.name, "window-size", "manual")
    tmux(a.name, "set-option", "-t", a.name, "status", "off")
    respawn = ["respawn-pane", "-k", "-t", a.name]
    if a.cwd:
        respawn += ["-c", str(Path(a.cwd).resolve())]
    for k, v in env.items():
        respawn += ["-e", f"{k}={v}"]
    respawn += ["-e", f"TERM={a.term}"]
    if a.colorterm:
        env["COLORTERM"] = a.colorterm
        respawn += ["-e", f"COLORTERM={a.colorterm}"]
    respawn.append(wrapper)
    tmux(a.name, *respawn, env={**env, **passed, "TERM": a.term})
    # Only names are printed; values (which may be secrets) never are.
    print(json.dumps({"session": a.name, "size": f"{a.cols}x{a.rows}", "term": a.term,
                      "sandbox": str(sandbox) if sandbox else None,
                      "env_set": sorted(set(env) | set(passed) | {"TERM"})}))
    return 0


def cmd_keys(a: argparse.Namespace) -> int:
    for _ in range(a.repeat):
        for k in a.keys:
            tmux(a.name, "send-keys", "-t", a.name, k)
            if a.delay:
                time.sleep(a.delay)
    return 0


def cmd_type(a: argparse.Namespace) -> int:
    if a.from_env:
        if a.from_env not in os.environ:
            sys.exit(f"tui.py type: env var {a.from_env} is not set")
        text = os.environ[a.from_env]
    elif a.text is not None:
        text = a.text
    else:
        sys.exit("tui.py type: give TEXT or --from-env VAR")
    tmux(a.name, "send-keys", "-t", a.name, "-l", text)
    if a.enter:
        tmux(a.name, "send-keys", "-t", a.name, "Enter")
    return 0


def cmd_wait(a: argparse.Namespace) -> int:
    pattern = re.compile(a.text, re.MULTILINE)
    deadline = time.monotonic() + a.timeout
    screen = ""
    while time.monotonic() < deadline:
        screen = capture(a.name)
        found = bool(pattern.search(screen))
        if found != a.gone:
            return 0
        time.sleep(POLL_SECONDS)
    what = "still present" if a.gone else "not found"
    print(f"tui.py wait: /{a.text}/ {what} after {a.timeout}s. Current screen:\n{screen}", file=sys.stderr)
    return 1


def cmd_wait_stable(a: argparse.Namespace) -> int:
    deadline = time.monotonic() + a.timeout
    last, since = None, time.monotonic()
    while time.monotonic() < deadline:
        screen = capture(a.name)
        # A blank screen while the app is still starting up is not "settled".
        blank = not screen.strip()
        if screen != last or (blank and not a.allow_blank):
            last, since = screen, time.monotonic()
        elif (time.monotonic() - since) * 1000 >= a.quiet_ms:
            return 0
        time.sleep(POLL_SECONDS)
    state = "still blank" if not (last or "").strip() else "still changing"
    print(f"tui.py wait-stable: screen {state} after {a.timeout}s", file=sys.stderr)
    return 1


def cmd_snap(a: argparse.Namespace) -> int:
    screen = capture(a.name, ansi=a.ansi, history=a.history)
    if a.out:
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(screen)
        print(str(out))
    else:
        sys.stdout.write(screen)
    return 0


def cmd_resize(a: argparse.Namespace) -> int:
    tmux(a.name, "resize-window", "-t", a.name, "-x", str(a.cols), "-y", str(a.rows))
    return 0


def cmd_status(a: argparse.Namespace) -> int:
    if tmux(a.name, "has-session", "-t", a.name, check=False).returncode != 0:
        print(json.dumps({"session": a.name, "exists": False}))
        return 1
    screen = capture(a.name, history=True)
    exit_code = None
    stty = None
    for line in screen.splitlines():
        if line.startswith(EXIT_MARK):
            value = line[len(EXIT_MARK):].strip()
            exit_code = int(value) if value.lstrip("-").isdigit() else -1
        elif line.startswith(STTY_MARK):
            stty = line[len(STTY_MARK):].split()
    info = {
        "session": a.name,
        "exists": True,
        "app_exited": exit_code is not None,
        "exit_code": exit_code,
        # After a clean exit the app should have left the alternate screen
        # and restored echo/canonical mode; otherwise the user's shell is broken.
        "alternate_screen_on": fmt(a.name, "#{alternate_on}") == "1",
        "cursor_visible": fmt(a.name, "#{cursor_flag}") == "1",
        "terminal_restored": None if stty is None else ("echo" in stty and "icanon" in stty),
        "stty": stty,
        "size": f"{fmt(a.name, '#{pane_width}')}x{fmt(a.name, '#{pane_height}')}",
        "cursor_xy": [int(fmt(a.name, "#{cursor_x}")), int(fmt(a.name, "#{cursor_y}"))],
    }
    print(json.dumps(info))
    return 0


def cmd_stop(a: argparse.Namespace) -> int:
    tmux(a.name, "kill-server", check=False)
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = p.add_subparsers(dest="cmd", required=True)

    s = sp.add_parser("start", help="launch an app")
    s.add_argument("--name", required=True)
    s.add_argument("--cols", type=int, default=120)
    s.add_argument("--rows", type=int, default=40)
    s.add_argument("--term", default="xterm-256color", help="TERM for the app, e.g. xterm-256color, dumb, linux")
    s.add_argument("--colorterm", default="truecolor",
                   help="COLORTERM for the app (default truecolor, like most modern terminals; '' to test 256-colour terminals)")
    s.add_argument("--cwd")
    s.add_argument("--env", action="append", help="NAME=VALUE (non-secret only; repeatable)")
    s.add_argument("--pass-env", action="append", help="pass a variable through by NAME (use for secrets)")
    s.add_argument("--isolate", nargs="?", const="auto",
                   help="fresh HOME/XDG dirs; optional path (default: a new temp dir)")
    s.add_argument("command", nargs=argparse.REMAINDER)
    s.set_defaults(fn=cmd_start)

    k = sp.add_parser("keys", help="send key names")
    k.add_argument("--name", required=True)
    k.add_argument("--repeat", type=int, default=1)
    k.add_argument("--delay", type=float, default=0.05, help="seconds between keys")
    k.add_argument("keys", nargs="+")
    k.set_defaults(fn=cmd_keys)

    t = sp.add_parser("type", help="send literal text")
    t.add_argument("--name", required=True)
    t.add_argument("--from-env", help="type the value of this env var (never printed)")
    t.add_argument("--enter", action="store_true", help="press Enter afterwards")
    t.add_argument("text", nargs="?")
    t.set_defaults(fn=cmd_type)

    w = sp.add_parser("wait", help="wait for text")
    w.add_argument("--name", required=True)
    w.add_argument("--text", required=True, help="regular expression")
    w.add_argument("--timeout", type=float, default=10.0)
    w.add_argument("--gone", action="store_true", help="wait until it disappears")
    w.set_defaults(fn=cmd_wait)

    ws = sp.add_parser("wait-stable", help="wait for the screen to settle")
    ws.add_argument("--name", required=True)
    ws.add_argument("--quiet-ms", type=int, default=500)
    ws.add_argument("--timeout", type=float, default=10.0)
    ws.add_argument("--allow-blank", action="store_true", help="treat an empty screen as settled")
    ws.set_defaults(fn=cmd_wait_stable)

    c = sp.add_parser("snap", help="capture the screen")
    c.add_argument("--name", required=True)
    c.add_argument("--out", help="write to this file instead of stdout")
    c.add_argument("--ansi", action="store_true", help="keep colour/style escapes")
    c.add_argument("--history", action="store_true", help="include scrollback")
    c.set_defaults(fn=cmd_snap)

    r = sp.add_parser("resize", help="resize the terminal")
    r.add_argument("--name", required=True)
    r.add_argument("--cols", type=int, required=True)
    r.add_argument("--rows", type=int, required=True)
    r.set_defaults(fn=cmd_resize)

    st = sp.add_parser("status", help="session state as JSON")
    st.add_argument("--name", required=True)
    st.set_defaults(fn=cmd_status)

    sp_stop = sp.add_parser("stop", help="kill the session")
    sp_stop.add_argument("--name", required=True)
    sp_stop.set_defaults(fn=cmd_stop)

    a = p.parse_args()
    if getattr(a, "command", None) and a.command[:1] == ["--"]:
        a.command = a.command[1:]
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
