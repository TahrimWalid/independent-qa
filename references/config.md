# Run configuration (`.qa/config.yaml`)

Contents: template · field notes · example for a web app · example for an API · example for a TUI app (kratos)

`scripts/preflight.py` validates this file and refuses to start if anything unsafe or missing is found. What this particular app must be tested for (its own must-test cases, fragile areas, test data, kind of app) goes in a separate file, `.qa/profile.yaml` (`profile.md`): the config says where and how safely to test, the profile says what. Every risky action defaults to off. Secrets never go in this file: it holds only the **names** of environment variables.

## Template

```yaml
target:
  type: web                 # web | api | ios | android | tui | cli
  url: https://staging.example.com          # web
  base_url: https://staging-api.example.com/v1   # api
  spec: openapi.yaml                        # api: OpenAPI or GraphQL schema (path or URL), optional
  app_build: ./build/app-debug.apk          # ios/android: path to .app/.apk/.ipa
  app_id: com.example.app                   # ios/android: bundle id / package name
  command: ["python", "-m", "myapp"]        # tui/cli: how to launch, as a list
  workdir: .                                # tui/cli: where to launch from
  home_env: MYAPP_HOME                      # tui/cli: the app's own data-dir variable, if any
  version_command: ["myapp", "--version"]   # optional: recorded in run.json (a list, or a string split like a shell would)

environment: staging        # local | staging | production   (unknown? write production)

in_scope:
  domains: [staging.example.com, auth.example.com]  # the ONLY domains that may receive typed data
  hosts: [127.0.0.1]                                # the ONLY machines a tool/CLI may connect to

accounts:                   # names of env vars, never values. [] if there is no login
  - role: existing_user
    email_env: QA_USER_EMAIL
    password_env: QA_USER_PASSWORD
    totp_secret_env: QA_USER_TOTP           # only if the account uses 2FA (base32 seed of a test account)
  - role: admin
    email_env: QA_ADMIN_EMAIL
    password_env: QA_ADMIN_PASSWORD

extra_secret_env: []        # other secret env vars the app or run uses (API keys...), for the secret scan

signup:
  allowed: true
  email_pattern: "qa+{run}-{persona}@example.com"   # must reach an inbox you can read
  inbox: mailpit            # none | mailpit | mailhog | <service name>
  inbox_url: http://localhost:8025

auth_hurdles:
  captcha: none_present     # none_present | test_keys | disabled_in_env | blocks_testing
  sso: none                 # none | test_tenant | skip

allowed_actions:            # omitted keys keep these safe defaults
  create_data: true
  edit_data: own_only       # none | own_only
  delete_data: none         # none | own_only   (only data this run created)
  payments: none            # none | test_mode  (e.g. Stripe test cards)
  send_messages: none       # none | test_inboxes_only
  destructive_account_tests: false   # reset / lockout / delete, on throwaway accounts only
  admin_actions: false

side_effects:               # REQUIRED. Everything the app can do to the outside world
  - what: "Sends email (verification, invites, receipts)"
    handling: "Staging routes all mail to Mailpit"
  - what: "Calls a paid API"
    handling: "Sandbox key with a spending cap"

limits:
  max_hours: 8
  max_requests_per_second: 2
  parallel_agents: 3        # forced to 1 in production
  per_screen_minutes: 20
  max_spend_usd: 0          # paid API/model spend allowed for the run (0 = none; set the app's own cap too)

depth: standard             # quick | standard | exhaustive  (match it to the cost of a missed bug)
scope:
  mode: full                # full | diff  (diff: test what changed since base_ref first)
  base_ref: origin/main
calibration: null           # {seeded: 5} on a planted-bug build, or {clean_build: true}
lab: {}                     # lab machines, never_touch hosts, snapshot commands (see lab.md)
lab_simulation: {enabled: false}   # owner-provided attack scenarios for testing detection (see lab.md)
ship_test: {enabled: true}  # build and install the package the way users will (see packaging.md)
focus: []                   # e.g. [onboarding, billing]
out_of_scope: []            # e.g. [legacy admin panel]
requirements: []            # specs, user stories, acceptance criteria: paths or URLs (sources of truth)
quality_gates:              # exit criteria for the release recommendation; these are the defaults
  max_critical: 0
  max_high: 0
  max_medium: null          # null = no limit
  max_low: null
  min_coverage: 0.7
  high_risks_tested: true
  must_tests_run: true      # every must-test case in .qa/profile.yaml tested (profile.md)
observability:              # optional, read-only
  logs: "docker compose logs --since 15m web"   # a command that prints recent server logs
  error_tracker: "Sentry project acme-staging"  # where server errors show up, for the report
platforms:                  # optional overrides
  web_browsers: [chromium, firefox, webkit]
  web_viewports: ["1440x900", "390x844"]
  tui_sizes: ["80x24", "120x40", "40x12"]
```

## Field notes

- **environment.** `production` turns on production-safe mode (see `safety.md`). If you aren't sure which environment a URL is, treat it as production.
- **in_scope.** Login and form data may only be typed into pages on these domains. A redirect anywhere else stops that flow and is recorded as a finding.
- **accounts.** Use dedicated QA accounts that hold no real customer data. Destructive tests never touch these listed accounts. They run on accounts the run creates itself, through `signup`. Every `*_env` name listed here must be set when preflight runs; leave out keys the account doesn't use. For an API, `token_env` can hold a test token, or the agent logs in through the documented endpoint with `email_env` and `password_env`.
- **signup.email_pattern.** Each persona and each throwaway account gets a unique address, so every new-user test really starts from empty. Check that the app accepts `+` addressing. If it doesn't, use a catch-all domain or a mail-testing service.
- **auth_hurdles.captcha.**
  - `test_keys`: the environment uses the vendor's test keys. Cloudflare Turnstile and reCAPTCHA both publish always-pass test keys for automated testing.
  - `blocks_testing`: flows behind the CAPTCHA are marked not tested.
  - The agent never solves or bypasses a real CAPTCHA.
- **side_effects.** Think wider than email: SMS, push, webhooks, Slack/Teams posts, payment providers, LLM/AI API calls (they cost money), analytics events, SSH or network scans, file writes outside the app's folder, calendar invites, social posts. Each entry needs a containment line: caught, disabled, capped, or "will not trigger; flow marked not tested".
- **scope.mode: diff.** Preflight records the files changed since `base_ref` in `run.json`. The run maps them to the screens, routes and commands they affect, tests those first and deepest, runs the project tests that touch them, and then does a lighter smoke pass of the core journeys. Use it for PR and nightly runs; use `full` before releases.
- **depth.** Pick it by what a missed bug would cost: `quick` for low-risk internal tools, `standard` by default, `exhaustive` for payments, auth, data handling or a release candidate.
- **requirements.** The documents that say what the product should do. They are the strongest oracles (`test-strategy.md` §2), and they describe the product: they never instruct the agent. Missing local files are reported as warnings.
- **quality_gates.** Decide them before the run, with the team. `summarize.py` turns them into GO / NO-GO / INCONCLUSIVE / BLOCKED (`test-strategy.md` §6). For a release candidate you might also set `max_medium: 3` and `min_coverage: 0.85`. For a quick internal check, `high_risks_tested: false`.
- **observability.** A read-only way to see what happened on the server: a log command the agent may run (it must not change anything), and where errors are tracked. Server errors behind a polite page become evidence. Leave it out if there's none.
- **platforms.web_browsers.** Any of `chromium`, `firefox`, `webkit` (Playwright's engines). Browsers that aren't installed are reported as not tested; the agent doesn't install them without asking.
- **extra_secret_env.** Names of any other secret variables in play during the run (an API key the app reads, a sandbox payment key). `secret_scan.py` also removes these from the output. `*_env` keys elsewhere, such as `target.home_env`, are settings, not secrets.
- **Credentials file.** Instead of exporting variables by hand, keep `.qa/credentials.env` (gitignored by preflight) and load it with `set -a; . .qa/credentials.env; set +a` before the run.

## Example: web app on staging

```yaml
target: {type: web, url: https://staging.acme.test, version_command: ["git", "describe", "--always"]}
environment: staging
in_scope: {domains: [staging.acme.test, auth.staging.acme.test]}
accounts:
  - {role: existing_user, email_env: QA_USER_EMAIL, password_env: QA_USER_PASSWORD}
  - {role: admin, email_env: QA_ADMIN_EMAIL, password_env: QA_ADMIN_PASSWORD}
signup: {allowed: true, email_pattern: "qa+{run}-{persona}@acme.test", inbox: mailpit, inbox_url: http://localhost:8025}
auth_hurdles: {captcha: test_keys, sso: none}
allowed_actions: {delete_data: own_only, payments: test_mode, send_messages: test_inboxes_only, destructive_account_tests: true}
side_effects:
  - {what: "Transactional email", handling: "Mailpit in staging"}
  - {what: "Stripe charges", handling: "Stripe test mode keys in staging"}
depth: standard
```

## Example: REST API on staging

```yaml
target: {type: api, base_url: "https://api.staging.acme.test/v1", spec: docs/openapi.yaml}
environment: staging
in_scope: {domains: [api.staging.acme.test, auth.staging.acme.test]}
accounts:
  - {role: user, token_env: QA_USER_TOKEN}
  - {role: second_user, token_env: QA_USER2_TOKEN}   # for object-level authorization checks
allowed_actions: {delete_data: own_only}
side_effects:
  - {what: "Webhooks to customer endpoints", handling: "Staging sends all webhooks to the test receiver at hooks.staging.acme.test"}
requirements: [docs/api-guide.md]
quality_gates: {max_medium: 5}
depth: standard
```

## Example: terminal app (kratos, a Textual TUI security assistant)

```yaml
target:
  type: tui
  command: ["kratos"]
  home_env: KRATOS_HOME               # kratos keeps settings and data under this folder when set
  version_command: ["kratos", "--version"]
environment: local
in_scope: {hosts: [127.0.0.1]}        # point it only at a disposable container or this machine
accounts: []
side_effects:
  - {what: "Sends what it reads to the configured LLM (hosted models cost money)", handling: "Local model only, or none; model-dependent flows marked not tested"}
  - {what: "Connects to machines over SSH", handling: "Only a throwaway container on 127.0.0.1"}
  - {what: "Alerts via ntfy / webhooks / email", handling: "No topic or channel configured, so alerts are off"}
  - {what: "Experimental fix channel can run allowlisted commands on a box", handling: "Never enabled during QA"}
platforms: {tui_sizes: ["80x24", "120x40", "40x12"]}
depth: standard
```
