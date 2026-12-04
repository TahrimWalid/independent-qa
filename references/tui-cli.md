# Terminal apps: TUIs and interactive CLIs

Contents:
1. Tools
2. Driving an app with `scripts/tui.py`
3. Isolation
4. Coverage matrix: TUI
5. Coverage matrix: CLI behaviour
6. Judging what you see (common false alarms)
7. Evidence: screenshots and contrast
8. Regression tests by framework
9. Worked example: kratos

## 1. Tools

- **`scripts/tui.py`** (bundled, needs tmux ≥ 3.0). It runs the app in a real terminal of a fixed size on a private tmux server. You send keys, read the screen as text, resize it, and check the exit code and whether the terminal was restored. Use this for exploratory and persona passes.
- **@microsoft/tui-test**: a Playwright-like framework for terminals, with a real PTY per test and built-in snapshots. Good for durable regression tests in any language.
- **The app's own framework tooling** for regression tests: Textual (`App.run_test()` + Pilot, `pytest-textual-snapshot`), Ratatui (`TestBackend` + `insta`), Bubble Tea (`teatest`), Ink (`ink-testing-library`).

## 2. Driving an app with `scripts/tui.py`

```bash
T=<skill_dir>/scripts/tui.py
R=<run_dir>
python3 $T start --name p1 --cols 80 --rows 24 --isolate $R/sandbox/p1 \
    --env MYAPP_HOME=$R/sandbox/p1/app --env PATH="$PATH" -- myapp
python3 $T wait --name p1 --text 'Welcome|Login' --timeout 30   # regex; exit 1 + screen dump on timeout
python3 $T wait-stable --name p1 --quiet-ms 800                 # screen settled (blank doesn't count)
python3 $T snap --name p1 --out $R/evidence/p1-01-start.txt     # text; add --ansi for colours
python3 $T keys --name p1 Down Down Enter                       # tmux key names: Enter Escape Tab BTab Up C-c F1 PPage NPage
python3 $T type --name p1 "O'Brien 🚀"                          # literal text
python3 $T type --name p1 --from-env QA_USER_PASSWORD --enter   # secret typed, never printed
python3 $T resize --name p1 --cols 40 --rows 12                 # sends SIGWINCH
python3 $T status --name p1   # {"app_exited", "exit_code", "alternate_screen_on", "terminal_restored", ...}
python3 $T stop --name p1
```

- **Always `wait` or `wait-stable` after an action before you snap.** Apps render asynchronously.
- **`--pass-env NAME`** passes a variable by name, for secrets the app reads from its environment. The value travels only through the private tmux server's environment, never on a command line, so it can't be read from the process list. Use `--env` only for values that aren't secret.
- **After the app exits**, the session stays open, so `status` can report the exit code and whether echo/canonical mode were restored.
- **Colour mode.** `start` sets `COLORTERM=truecolor` by default, as most modern terminals do. Run the theme checks a second time with `--colorterm ''` to see what users of 256-colour terminals get; frameworks pick different colours in that mode.

## 3. Isolation (mandatory)

- **Fresh state for every persona and every run.** Use `--isolate <run_dir>/sandbox/<name>`, which gives the app a fresh HOME, XDG_CONFIG/DATA/CACHE/STATE_HOME and TMPDIR. Also set the app's own data-dir variable (`target.home_env`) inside the sandbox. This is what makes "first run" really a first run, and it keeps the user's real config, keys and history untouched.
- **Network-capable apps** (SSH, scanners, API clients) only touch `in_scope.hosts`. Use a disposable container for targets.
- **Apps that call paid APIs or LLMs:** see `safety.md` §7.

## 4. Coverage matrix: TUI

Add rows to `coverage.csv` with area = screen or flow.

**Sizes and layout** (`platforms.tui_sizes`, default 80×24, 120×40, 40×12)
- Every screen at each size. Content is either fully visible or visibly scrollable (scrollbar or "more" hint). Key hints and the focused input stay reachable.
- Resize while on each screen, including shrinking below the minimum. Expect no crash, no garbled layout after growing back, and a clear "terminal too small" message if the app has a minimum size.
- Long values (names, paths, error messages) are wrapped or truncated with an ellipsis, not cut off mid-border.
- When sizes × `TERM` × `NO_COLOR` × locale multiply, build the matrix with `scripts/pairwise.py` (`test-design.md` §4), for example `--factor size=80x24,120x40,40x12 --factor TERM=xterm-256color,screen,dumb --factor NO_COLOR=unset,1`.

**Keyboard and navigation**
- Every keybinding shown in the footer, help screen or docs does what it says. Keys that aren't documented do nothing harmful.
- Tab/Shift-Tab focus order. Focus is always visible. Esc backs out of every dialog. There's always a visible way to quit.
- Text inputs: unicode and emoji (no misaligned columns from wide characters), paste, very long input, Backspace at the start, cursor keys.
- Mouse clicks, if the app advertises mouse support.

**Lifecycle**
- First run with an empty home: does the onboarding make sense to a newcomer (persona pass)?
- Quit by every documented route (q, Ctrl-Q, menu). Then `status` must show exit code 0, `alternate_screen_on: false`, `terminal_restored: true` and `cursor_visible: true`. A broken shell after quitting is a high-severity finding.
- Ctrl-C and Ctrl-Z: see §6 before judging.
- Restart: is data and state from the previous session kept, and is anything that should reset actually reset?
- Running a second copy at the same time: locking, or at least a clear message.

**Rendering environments**
- `--term xterm-256color` (default), `--term linux` (16 colours), `--term dumb`.
- `NO_COLOR=1` (`--env NO_COLOR=1`): colour should be off or reduced to monochrome, and meaning must not depend on colour alone.
- Light vs dark terminal themes, if the app has themes. Check that text stays readable.

**Errors and long operations**
- Errors are shown in the UI with a next step, not as a raw traceback that wrecks the screen.
- Long operations show progress and can be cancelled. The UI stays responsive (keys work) while work runs.

## 5. Coverage matrix: CLI behaviour

These follow the Command Line Interface Guidelines (clig.dev). Run them directly in the shell, with output captured into evidence files.

- `--help` / `-h` works (also on subcommands) and exits 0. `--version` works. Running with no arguments either shows help or opens the app on purpose.
- Unknown command or flag: a plain-language error with a suggestion, and a **non-zero exit code**. Success exits 0.
- Output goes to the right place: primary output to stdout, errors and logs to stderr. Check with `cmd 1>out.txt 2>err.txt`.
- Not a TTY (`cmd < /dev/null | cat`): no prompts, no hanging, no animation or escape garbage. A full-screen app should explain that it needs a terminal and exit non-zero.
- `NO_COLOR=1`, `TERM=dumb` and `--no-color` (if offered) turn colour off.
- Dangerous actions ask for confirmation. Non-interactive use requires an explicit `--force` (or similar) flag.
- Config precedence: flags > environment variables > project config > user config > system config. Check that a flag really overrides config.
- A corrupt or missing config file gives a clear message, not a traceback. File permission denied gives a clear message.
- Secrets aren't echoed while typing, and aren't shown in `--help` or error output.

## 6. Judging what you see (common false alarms)

- **"Cut off" content:** first check for a scrollbar or scroll indicator and try PgDn/Down/mouse wheel. It's a finding only if the content or controls can't be reached at all.
- **Ctrl-C:** many full-screen TUIs deliberately use Ctrl-C for copy or cancel and quit with q or Ctrl-Q (Textual's default is Ctrl-Q). It's a finding only if there's no visible, documented way to quit, or if Ctrl-C does something destructive.
- **NO_COLOR with greyscale:** some frameworks (Textual among them) turn NO_COLOR into monochrome greys rather than none. Note it; it's a finding only if information is lost.
- **A blank first frame** is often the app still starting. `wait-stable` already ignores blank screens; give heavy apps up to 30 s before calling it a startup failure.
- **Before reporting anything**, re-run it at 80×24 with `TERM=xterm-256color`. If it only happens in unusual setups, say so in the finding and lower the severity accordingly.

## 7. Evidence: screenshots and contrast

Plain text snapshots can't show colour bugs, and "a screen that passes but looks broken" is still a bug. For every screen and theme you check:

```bash
python3 $T snap --name p1 --ansi --out $R/evidence/s1.ansi                       # screen with colour codes
python3 <skill_dir>/scripts/ansi_render.py svg s1.ansi --out s1.svg --png s1.png  # what a person sees
python3 <skill_dir>/scripts/ansi_render.py contrast s1.ansi [--region 3-24,9-92]  # WCAG contrast of every text run
```

- **Look at the PNG yourself** (open it with your image-reading tool). The contrast check finds unreadable colours; your eyes find layout, alignment and "this looks wrong" problems.
- **`contrast` flags text below 4.5:1** (the WCAG AA level for normal text); below 3:1 is severe. Run it on every theme, with a list row *selected*, on buttons, warnings and focused inputs. That's where unreadable combinations hide.
- **Text behind an open dialog is often dimmed on purpose.** Restrict the check to the dialog with `--region ROWS,COLS`, or the dimmed background will produce false alarms. Logos and wordmarks are also held to a looser standard: note them, don't rate them high.
- **Prove the checker can fail before trusting a clean result.** Feed it a known-bad screen (e.g. grey text on a grey background) once per run. A checker that never fails tells you nothing.
- **Textual apps:** `app.save_screenshot()` / `export_screenshot()` produce an exact SVG from inside the app. If the project already has a Textual harness, its screenshots are the most faithful; `ansi_render.py` works for any terminal app.
- Write the key sequence into each finding's `steps` exactly as sent (e.g. `keys: y`, `type: 10.0.0.5`, `resize 40x12`), so the verifier can replay it.
- Keep the `status` JSON as evidence for exit and restore findings.

## 8. Regression tests by framework

Put tests in `.qa/regression/tui/`. Mark tests for open bugs as expected failures with a `QA-NNN` comment.

| Framework | How |
|---|---|
| Textual (Python) | `async with app.run_test(size=(40, 12)) as pilot: await pilot.press("y")`, then assert on `app.query_one(...)`. Visual: `snap_compare(app_or_path, terminal_size=(40, 12), press=[...])`. Use `@pytest.mark.xfail(strict=True, reason="QA-NNN")` for open bugs. |
| Ratatui (Rust) | Render into `TestBackend`, assert the buffer or use `insta::assert_snapshot!`. Mark open bugs `#[ignore = "QA-NNN"]`. |
| Bubble Tea (Go) | `teatest.NewTestModel(...)`, send key messages, compare golden output. |
| Ink (Node) | `render(<App/>)` from `ink-testing-library`, `stdin.write(...)`, assert `lastFrame()`. |
| Any binary | `@microsoft/tui-test`: `test.use({ program: { file: "myapp" } })`, `terminal.submit(...)`, `expect(terminal.getByText(...)).toBeVisible()`. Or a shell script that uses `scripts/tui.py` and checks with `wait`. |

Follow the project's existing test style if it has one: look in its tests folder for `run_test`, `TestBackend` and similar.

## 9. Worked example: kratos (Textual TUI)

Kratos keeps all settings and data under `KRATOS_HOME` when it is set, so isolation is one variable. The setup and quit commands below were run against the real app while this skill was being written. The 40×12 finding they turned up is described at the end.

```bash
python3 $T start --name k1 --cols 40 --rows 12 --isolate $R/sandbox/k1 \
    --env KRATOS_HOME=$R/sandbox/k1/kratos --env PATH="$PATH" -- kratos
python3 $T wait --name k1 --text 'Welcome' --timeout 40
python3 $T keys --name k1 y
python3 $T wait --name k1 --text 'Default target'
python3 $T snap --name k1 --out $R/evidence/qa-001-target-40x12.txt
python3 $T type --name k1 "10.0.0.5"        # typed text is not visible at 40x12
python3 $T resize --name k1 --cols 80 --rows 24  # at 80x24 the input and "Enter save · esc cancel" appear, with the text
```

Things the config must contain for kratos: no hosted model (or a local one) so no money is spent, only a throwaway container as a target, no ntfy topic, and the experimental fix channel never enabled. Checks that passed: `--version`/`--help` exit 0; an unknown subcommand gives exit 2 with a pointer to `--help`; with no TTY it explains itself and exits 2; quitting with `q` gives exit 0 and a restored terminal. Low finding: at 40×12 the default-target dialog hides its input and key hints, with no scrollbar, so typed text is invisible.

The contrast check on the same app (default Slate Blue theme, truecolor) also found this, with the screenshot as evidence:
- The command palette's **selected row is unreadable**: Kratos sends identical text and background colours (`#7fa8bf` on `#7fa8bf`, 1.0:1).
- In the Kratos Red theme, the session screen's key hints measure 2.95:1 and the status bar 4.27:1, both below 4.5:1.

The palette's dimmed backdrop measured about 1.0:1 as well; that's intentional and is excluded with `--region`.
