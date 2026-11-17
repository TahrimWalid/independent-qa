# Web apps

Contents: tools · inventory · coverage matrix · auth and session checks · evidence · regression tests

## Tools (first available wins)

1. **Playwright**: the Playwright MCP server, or Playwright Test scripts. This is best for unattended, headless runs, and Playwright's own Planner/Generator/Healer test agents can turn plans into specs.
2. `agent-browser` CLI (Vercel Labs). It also ships a `dogfood` exploratory-QA skill.
3. gstack `browse`.
4. Claude in Chrome. Only when a human is present, since it drives the user's real browser profile.

Accessibility: `@axe-core/playwright`. Record tool names and versions in the report.

## Inventory

Build `<run_dir>/inventory.md` from three sources:

1. Crawl the navigation as each role: logged out, each fresh persona account, existing user, admin (if allowed).
2. Routes in the code (router files, `pages/` or `app/` directories, server route tables). Do this only after the persona pass.
3. Every form, button, link, menu, modal, toggle, upload and destructive action on each page.

A route that exists in code but isn't reachable from the UI is either a finding (an orphaned or hidden page) or a documented exception.

## Coverage matrix

Add one row per page and check to `coverage.csv`: `area,check,result,finding_ids,note`, with result `pass|fail|na|not_tested`. Depth decides how much to cover:

- **quick:** sign-up, login, the core action, payment (if any), on one desktop viewport.
- **standard:** every page × Interaction + Auth + Signals, two viewports.
- **exhaustive:** everything below, plus `edge-cases.md` on every input.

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
- Viewports from `platforms.web_viewports` (default 1440×900 and 390×844). Check for overlap, cut-off text, horizontal scroll, and tap targets under 44 px on mobile widths.
- Keyboard only: every action reachable, focus visible, tab order makes sense, Esc closes modals, focus returns afterwards.
- axe scan on every page; serious and critical violations become findings (`kind: accessibility`). Manually check headings, labels, alt text and contrast on the key flows.
- 200% zoom on key pages. Dark mode if supported.

**Signals (watch on every page)**
- Console errors and warnings. Failed requests (4xx/5xx). Requests to domains not listed in config or app docs (these could be trackers, or mistakes).
- A page taking more than about 3 s to become usable, layout shift, a frozen UI.
- Mixed content, missing security headers. Note these; don't probe further.

**Apps that run inside an AI assistant (MCP Apps / interactive connectors)**
- Test the app both standalone and inside a host that supports the MCP Apps extension.
- Inside the host, every action the assistant takes needs the user's approval. Test the approve path, the deny path and the "approve once, then the tool changes" path. Check that a denied action leaves no partial changes.

## Auth and session checks

Do these with the configured accounts. Destructive ones go in the final block and use throwaway accounts only (`safety.md` §5).

- Sign up end to end as a fresh persona account, including email verification from the test inbox.
- Log in / log out. Check "remember me". Logging out should invalidate the session: pressing back after logout must not show private data.
- Wrong password once on a normal account. The message must not reveal whether the email exists.
- Protected pages while logged out should redirect to login and then return to the intended page.
- Role boundaries: as a normal user, open admin pages through the UI and by direct URL to this app's own routes. Expect a clean denial (403 page or redirect), not a crash and not data. Only your own test accounts.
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
