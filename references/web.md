# Web apps

Contents: tools · inventory · coverage matrix · accessibility (WCAG 2.2 AA) · cross-browser · performance (Core Web Vitals) · auth and session checks · evidence · regression tests

## Tools (first available wins)

1. **Playwright**: the Playwright MCP server, or Playwright Test scripts. This is best for unattended, headless runs, and Playwright's own Planner/Generator/Healer test agents can turn plans into specs.
2. `agent-browser` CLI (Vercel Labs). It also ships a `dogfood` exploratory-QA skill.
3. gstack `browse`.
4. Claude in Chrome. Only when a human is present, since it drives the user's real browser profile.

Accessibility: `@axe-core/playwright`. Performance: Lighthouse CLI (`lighthouse`), or the browser's Performance API through Playwright. API calls: `curl` (`api.md`). Record tool names and versions in the report.

## Inventory

Build `<run_dir>/inventory.md` from three sources:

1. Crawl the navigation as each role: logged out, each fresh persona account, existing user, admin (if allowed).
2. Routes in the code (router files, `pages/` or `app/` directories, server route tables). Do this only after the persona pass.
3. Every form, button, link, menu, modal, toggle, upload and destructive action on each page.

A route that exists in code but isn't reachable from the UI is either a finding (an orphaned or hidden page) or a documented exception.

## Coverage matrix

Add one row per page and check to `coverage.csv`: `area,check,result,finding_ids,note,risk_ids`, with result `pass|fail|na|not_tested`. Depth decides how much to cover, and risk decides where to go deeper (`test-strategy.md` §3):

- **quick:** sign-up, login, the core action, payment (if any), on one desktop viewport and one browser.
- **standard:** every page × Interaction + Auth + Signals, two viewports; the core journeys in every configured browser; the API calls behind the core journeys (`api.md` §3–4).
- **exhaustive:** everything below, plus `edge-cases.md` on every input and the full environment matrix.

**Interaction**
- Every interactive element does something sensible. No dead buttons, no 404 links, no `href="#"` that goes nowhere.
- Forms: the valid path, each required field empty, invalid formats, boundaries (see `edge-cases.md`), double submit, pressing Enter to submit, browser autofill.
- Validation messages say what's wrong and how to fix it, appear next to the field, and the form keeps the user's input.
- Destructive actions ask for confirmation and say exactly what will happen. Check whether undo exists.

**State and navigation**
- Empty, one, many, very long content. Loading states. Error and offline states with a way to recover.
- Refresh mid-flow; back and forward (watch for "document expired" and double-posted transactions); deep-link into a mid-flow page; the same page in two tabs; bookmark a page and open it logged out.

**Auth and session**: see below.

**Presentation**
- Viewports from `platforms.web_viewports` (default 1440×900 and 390×844). Check for overlap, cut-off text, horizontal scroll at 320 px wide, and tap targets that are too small (see Accessibility).
- 200% zoom on key pages. Dark mode if supported.
- Accessibility and cross-browser checks: see the sections below.

**Signals (watch on every page)**
- Console errors and warnings. Failed requests (4xx/5xx). Requests to domains not listed in config or app docs (these could be trackers, or mistakes).
- A page taking more than about 3 s to become usable, layout shift, a frozen UI (see Performance).
- Mixed content, missing security headers. Note these; don't probe further.
- If `observability.logs` is configured, server-side errors in the logs while you used the page, even when the page looked fine.

**Apps that run inside an AI assistant (MCP Apps / interactive connectors)**
- Test the app both standalone and inside a host that supports the MCP Apps extension.
- Inside the host, every action the assistant takes needs the user's approval. Test the approve path, the deny path and the "approve once, then the tool changes" path. Check that a denied action leaves no partial changes.

## Accessibility (WCAG 2.2 AA)

The bar is WCAG 2.2 level AA. Accessibility laws usually require level AA, often of WCAG 2.1, and WCAG 2.2 AA includes everything in 2.1 AA.

- **Automated:** run axe on every page with the tags `wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa` and `wcag22aa`. Serious and critical violations become findings (`kind: accessibility`, oracle "Standard: WCAG 2.2 SC x.y.z"). Automated tools find only part of the problems, so the manual checks still matter.
- **Keyboard only:** every action reachable; focus always visible (2.4.7) and never hidden behind sticky headers, cookie banners or chat widgets (2.4.11); tab order makes sense; Esc closes modals, and focus returns afterwards; no keyboard traps (2.1.2).
- **Screen reader structure:** on the key flows, check headings, landmarks, form labels, alt text, button names and status messages (4.1.3) in the accessibility tree (Playwright's `locator.ariaSnapshot()`).
- **Contrast:** text at least 4.5:1 (3:1 for large text), and controls and focus indicators at least 3:1 (1.4.3, 1.4.11).
- **Reflow and text spacing:** usable at 320 CSS px wide without horizontal scrolling (1.4.10), and with increased text spacing (1.4.12).
- **New in WCAG 2.2:**
  - Targets at least 24×24 CSS px, or with enough spacing (2.5.8 Target Size Minimum, AA). Under 44×44 px is a low-severity note against the AAA level and Apple's guidance, not an AA failure.
  - Every drag action has a single-pointer alternative (2.5.7 Dragging Movements).
  - Help is in the same place on every page (3.2.6 Consistent Help).
  - A multi-step flow doesn't ask for the same information twice (3.3.7 Redundant Entry).
  - Login needs no puzzle or memory test, and allows paste and password managers (3.3.8 Accessible Authentication).

An accessibility blocker on a main flow is **high** (`reporting.md`).

## Cross-browser

Use the browsers from `platforms.web_browsers` (Playwright's `chromium`, `firefox` and `webkit`). If none are configured, use chromium, and at `standard` depth and above also firefox and webkit if Playwright has them installed. Browsers that aren't installed become `not_tested` rows with that reason. Never install browsers without asking (`safety.md` §12).

- `quick`: one browser.
- `standard`: the core journeys in every browser.
- `exhaustive`: every page.

When browsers, viewports, roles and locales multiply, build the matrix with `scripts/pairwise.py` (`test-design.md` §4).

Differences worth looking for:
- date and time inputs
- cookie and storage rules (WebKit is stricter about third-party and `SameSite` cookies)
- file upload and download
- clipboard access
- autofill styling
- scroll and sticky positioning
- newer CSS such as `:has()`, container queries and subgrid
- fonts and text wrapping

A bug in one browser is a finding with that browser in `platform`.

## Performance (Core Web Vitals, lab)

Measure the key pages, with the login page and the core-journey pages first. Use Lighthouse (`lighthouse <url> --only-categories=performance --output=json --chrome-flags="--headless=new"`) for pages you can open without logging in. Use the Performance API through Playwright (`largest-contentful-paint` and `layout-shift` entries) for pages behind login.

| Metric | Good | Poor |
|---|---|---|
| Largest Contentful Paint (LCP) | ≤ 2.5 s | > 4 s |
| Cumulative Layout Shift (CLS) | ≤ 0.1 | > 0.25 |
| Interaction to Next Paint (INP) | ≤ 200 ms | > 500 ms |

INP is a field metric. In the lab, use Lighthouse's Total Blocking Time as a stand-in (good ≤ 200 ms), and time slow clicks by hand.

Lab numbers depend on the machine running the test, so:
- report them as lab measurements, with the machine noted
- compare only runs on the same machine
- file a finding only for "poor" values, or for a clear regression since the previous run

This is page-load measurement, never load testing (`safety.md` §1).

## Auth and session checks

Do these with the configured accounts. Destructive ones go in the final block and use throwaway accounts only (`safety.md` §5).

- Sign up end to end as a fresh persona account, including email verification from the test inbox.
- Log in / log out. Check "remember me". Logging out should invalidate the session: pressing back after logout must not show private data.
- Wrong password once on a normal account. The message must not reveal whether the email exists.
- Protected pages while logged out should redirect to login and then return to the intended page.
- Role boundaries: as a normal user, open admin pages through the UI and by direct URL to this app's own routes. Expect a clean denial (403 page or redirect), not a crash and not data. Only your own test accounts. Write the expected access as a roles × actions matrix first (`test-design.md` §5), so no cell is forgotten.
- Session expiry, or deleting cookies mid-session: the next action should ask to log in again, without losing work silently if avoidable.
- *(Throwaway accounts, final block)* password reset, lockout after repeated wrong passwords (at most 5), email change, 2FA enrol/disable, account deletion. After deletion, the old credentials must no longer work.

## Evidence

- One screenshot per finding at minimum, named `qa-NNN-short-name.png`, with sensitive fields masked (Playwright `page.screenshot({ mask: [locator] })`).
- The console excerpt and the failing request (method, URL path, status). Strip auth headers and cookies.
- For timing or animation bugs, a short video. Videos can show typed secrets, so record only after login, and `secret_scan.py` can't see inside video frames.

## Regression tests

- Write them in the project's existing E2E framework. If there isn't one, use Playwright Test.
- Put them in `.qa/regression/web/`.
- Read credentials only through `process.env`.
- Mark tests for open bugs as expected failures with `test.fail()` and a comment `// QA-NNN`. They pass once the bug is fixed, so they tell you when it is.
- Run them once and record the results in the report.
