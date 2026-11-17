# Mobile apps (iOS / Android)

Contents: tools · setup · coverage matrix (I SLICED UP FUN) · evidence · regression tests

## Tools (first available wins)

1. **Maestro** through its MCP server or the CLI. It inspects the live view hierarchy, runs flows and saves them as YAML under `.maestro/`. It works for native, React Native and Flutter apps on simulators/emulators and physical Android devices.
2. **mobile-mcp** (Mobile Next): drives iOS and Android through accessibility data plus screenshots.
3. **agent-device** (Callstack): a CLI for iOS, Android, simulators and real devices, with evidence capture.

Platform tools you will need: Xcode (`xcrun simctl`) for iOS simulators and `adb` for Android. Record device model, OS version and app build in the report.

## Setup

- Install the build from `target.app_build`, or use the installed `target.app_id`.
- **Uninstall first**, so first-launch onboarding really runs. A pre-used install hides the new-user experience.
- Use one simulator/emulator per persona, or wipe app data between personas.
- Pass credentials to flows through environment variables (Maestro flows can use `${NAME}` placeholders). Never write them into YAML.

## Coverage matrix

This follows Jonathan Kohl's mnemonic I SLICED UP FUN. Add rows to `coverage.csv` with area = screen or flow.

| Letter | What to check |
|---|---|
| **I**nputs | The keyboard type matches the field (email, number, phone). Autocorrect and autocapitalise behave sensibly (and are off for usernames). Paste works. The hardware back button (Android). |
| **S**tore | Store listing screenshots and description match the app. First-launch experience after a fresh install. |
| **L**ocation | Permission prompts appear only when needed and explain why. Denying a permission doesn't trap the user. Location off or approximate. |
| **I**nteractions | **Interruptions**: incoming call or notification, switching apps, locking the screen mid-flow, low-battery mode. Coming back must keep state. |
| **C**ommunication | Push notifications (only to test devices): opening one deep-links to the right screen. Share sheets. |
| **E**rgonomics | One-handed reach, tap targets of at least 44 pt (iOS) / 48 dp (Android), rotation (or rotation correctly locked), split screen / foldables if supported. |
| **D**ata | Persistence after force-quit and relaunch. Offline, then online again: no duplicates, no lost edits. App upgrade from the previous version keeps data (if the old build is available). |
| **U**sability | Persona pass findings. Platform conventions (back navigation, swipe gestures, iOS vs Material patterns). |
| **P**latform | Smallest and largest supported screens; oldest supported OS version; dark mode; Dynamic Type / font scale at maximum; screen reader (VoiceOver/TalkBack) labels on the key flows. |
| **F**unction | The same functional, auth and edge-case checks as web (`web.md` Interaction + Auth sections, `edge-cases.md`). |
| **U**ser scenarios | End-to-end journeys from the persona goals, start to finish, on a fresh install. |
| **N**etwork | Airplane mode, slow 3G-like conditions (Android emulator network speed / iOS Network Link Conditioner), switching Wi-Fi ↔ cellular mid-request, captive portal. |

## Evidence

- A screenshot per finding (`qa-NNN-*.png`). Avoid screens where a password is visible (for example with "show password" toggled on).
- Device logs around the failure, filtered to the app: `adb logcat --pid=$(adb shell pidof -s <app_id>)`, or `xcrun simctl spawn booted log stream --predicate 'process == "<AppName>"'`.
- For crashes, the stack trace or crash log, and the steps.

## Regression tests

- Write Maestro flows into `.qa/regression/mobile/` (or the project's existing Detox/Appium/XCUITest suite if there is one).
- Maestro has no expected-failure marker, so put flows for open bugs in `.qa/regression/mobile/known-bugs/` with a `# QA-NNN` comment at the top. Move each one into the main folder once its bug is fixed.
- Run each flow once and record the result.
