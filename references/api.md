# APIs (REST and GraphQL)

Contents:
1. Setup and tools
2. Inventory
3. Coverage matrix
4. Authentication and authorization
5. Evidence
6. Regression tests

Use this for `target.type: api`. For web and mobile apps, also apply §3 and §4 at `standard` depth and above to the API calls the app makes, as seen in the browser's network log or the device's logs. The rules in `safety.md` apply in full: there are no fuzzers, scanners, injection payloads, request floods or brute force here. Every value sent is the kind a careful client could send by mistake.

## 1. Setup and tools

```yaml
target: {type: api, base_url: "https://staging-api.example.com/v1", spec: openapi.yaml}
in_scope: {domains: [staging-api.example.com, auth.staging.example.com]}
accounts:
  - {role: user, token_env: QA_USER_TOKEN}            # or email_env + password_env, using the documented login
  - {role: second_user, token_env: QA_USER2_TOKEN}
```

- **Tools:** `curl` is always enough. Prefer the project's own API client, test helpers or collections (Postman/Newman, Bruno, `.http` files) if it has them. Validate responses against the spec with a schema validator (Python `jsonschema` or `openapi-core`, for example). That is passive checking, not fuzzing.
- **Secrets:** write `-H "Authorization: Bearer $QA_USER_TOKEN"` with the variable left unexpanded in what you type, and never echo it. Don't use `curl -v` or `--trace` for evidence, because they print the request's `Authorization` header. Use `-i` (response headers) or `-w '%{http_code}'` instead.
- **Pace:** stay under `limits.max_requests_per_second`. No loops that hammer an endpoint. In production, keep to reads plus whatever `allowed_actions` permits on your own records.
- **Personas for an API** are developers. Use goals such as "get a token and make my first successful call using only the public docs", and "work out from the error alone why my request was rejected" (`personas.md`).

## 2. Inventory

Build `<run_dir>/inventory.md`, one line per operation: method, path, auth required, roles, parameters, documented responses. Use three sources:

1. The spec (`target.spec`: OpenAPI, or a GraphQL schema).
2. The routes in the code. Read them only after the persona pass.
3. The calls a web or mobile client really makes.

An operation in the code but not in the spec, or the other way round, is a finding (`kind: docs`) or a question. Undocumented and forgotten endpoints are where security problems hide (OWASP API9, improper inventory management).

## 3. Coverage matrix

Add rows to `coverage.csv` with area = the operation (`GET /orders/{id}`), linked to risks.

**Contract (does it match the spec and HTTP?)**
- Status codes match the spec and HTTP meaning:
  - `201` with a `Location` header on create, `204` with no body
  - `400` or `422` for bad input, `401` with no or bad credentials, `403` or `404` for someone else's object
  - `405` for the wrong method, `415` for the wrong content type
- Response bodies validate against the schema: required fields present, types right, nothing undocumented, nothing sensitive.
- Formats are consistent: dates in ISO 8601 with a time zone, IDs of one type, money as minor units or decimal strings with a currency, one naming style.

**Input validation (partitions and boundaries, `test-design.md` §1)**
- Leave out required fields, send wrong types, empty strings, too-long values, out-of-range numbers, unknown enum values and unknown extra fields.
- Expect a `4xx` whose message names the field. A `500` is a finding.
- These are ordinary wrong values, the same benign probes as `edge-cases.md`. Never injection strings.

**Behaviour**
- Follow the data: create → read → list → update → read → delete → read (`404`) → list (gone).
- Pagination: first page, last page, past the end, the maximum page size, stable order across pages, and totals that match.
- Every documented filter and sort, alone and combined (pairwise when there are many).
- Idempotency: repeat a `PUT` or `DELETE` and check the result is the same. Send a `POST` twice with the same `Idempotency-Key`, if the API supports one, and expect one object.
- Partial updates: a `PATCH` must not blank out fields it didn't mention.
- Concurrency: if the API uses `ETag` / `If-Match`, an update with a stale ETag gets `412`.

**Errors**
- One consistent error format (RFC 9457 problem details, if the API claims it), with a useful message and a request ID.
- No stack traces, SQL, internal hostnames or file paths.

**Observe only (never trigger)**
- Rate limits: read the documented limits and the rate-limit headers on normal responses. Don't send bursts to provoke a `429`.
- CORS: the response to the app's own origin. Note `Access-Control-Allow-Origin: *` on endpoints that use credentials.
- Caching: private data needs `Cache-Control: no-store` (or `private`).
- Speed: note the response time of normal requests. A list that takes over a second at normal sizes is worth a finding. Never load test.

**Compatibility (diff mode)**
- Compare the spec at `base_ref` (`git show <base_ref>:<spec path>`) with the current one. Removed or renamed fields, changed types, newly required parameters and narrowed enums break existing clients. Each is a finding unless the API's version changed.

**Webhooks and background jobs**
- Delivery goes only to the test receiver listed in `side_effects`. Check the signature header, retries after a failure, and that job-status endpoints move through their states (`test-design.md` §3).

**GraphQL**
- Errors come back in `errors`, with a meaningful message.
- Introspection left on in production is a note.
- Deep or very large queries: read the documented depth and complexity limits. Don't test them by sending heavy queries.

## 4. Authentication and authorization

Broken object-level authorization is the top API risk in OWASP's API Security Top 10 (2023, API1). Use only accounts and objects this run created, or the listed QA accounts in their own data.

- **No credentials or bad credentials.** With no token, a malformed token, or an expired token (one you saw expire, or one revoked by logging out), every non-public operation returns `401`. Never `200`, and never `500`.
- **Object level (API1).** As user A, create an object. As user B, try `GET`, `PUT`/`PATCH` and `DELETE` on A's object ID. Expect `403` or `404`, then check as A that nothing changed. Use only IDs your own accounts created. Never guess, count through or harvest IDs.
- **Property level (API3).** Responses must not include fields the caller shouldn't see: password hashes, internal flags, other users' emails. Whether an update accepts fields it shouldn't (`role`, `owner_id`, `is_admin`, `price`) is checked by **reading the code and the schema**, not by sending them. Report it with a confidence (`security.md` §4).
- **Function level (API5).** As a normal user, call the admin operations listed in the spec, using **safe methods only** (`GET`, `HEAD`). Expect `403`. Never call a state-changing admin operation as a normal user.
- **Tokens.** Tokens never appear in URLs or query strings, and never come back in responses or error messages. Logout or revoke really invalidates the old token. Refresh works as documented.

If any check succeeds where it should be denied, stop that line of testing at once. Record what you saw (`kind: security`), and don't use the access any further (`safety.md` §1). The roles × actions matrix in `test-design.md` §5 keeps this systematic.

## 5. Evidence

Save each finding's exchange as `evidence/qa-NNN-<short-name>.http`:

```http
### QA-012: B can read A's booking
GET /v1/bookings/8841 HTTP/1.1
Host: staging-api.example.com
Authorization: <QA_USER2_TOKEN, removed>

HTTP/1.1 200 OK
Content-Type: application/json

{"id": 8841, "owner": "qa+run-a@example.test", "...": "(trimmed)"}
```

Remove the values of `Authorization`, `Cookie`, `Set-Cookie` and any API key. `secret_scan.py` checks the run directory as well, but write the evidence clean in the first place.

## 6. Regression tests

- Use the project's API test framework if it has one: pytest with requests or httpx, Jest or Vitest with supertest, REST Assured, or Newman/Bruno collections. Otherwise use pytest with httpx in `.qa/regression/api/`.
- Read tokens from the environment only.
- Mark tests for open bugs with `@pytest.mark.xfail(reason="QA-NNN", strict=True)`, or your framework's expected-failure marker. They start passing once the bug is fixed, so they tell you when it is.
- Run them once and record the results in the report.
