# Insurance Claims M4 + M5

## Scope and deployment status

This implementation adds claim-bound customer access, persisted editing and
attestation, durable metadata SSE, and queued SMS/WhatsApp link delivery. The
application still owns AgentRuntime, PostgreSQL jobs, authorization and lifecycle.
There is no new queue, scheduler, agent framework or insurer-submission path.

Live messaging is disabled by default. No real SMS, WhatsApp message or telephone
call was sent during implementation. Real provider delivery remains **UNVERIFIED**.
Evidence upload, PDFs, identity verification/OTP and real M3 phone acceptance are
outside this milestone. Required evidence remains pending, not fabricated.

The development database was not migrated. The pre-existing uncommitted claims
and telephony implementation remains in place on main; no Git synchronization,
branch switch, commit or push was performed.

## Customer identity and credential lifecycle

Staff organization membership authorizes issuing a link to the registration's
server-stored recipient. Editing `contactNumber` does not change this destination.
Customers receive no staff membership or JWT. A link proves possession, not legal
identity or verified ownership of a phone/policy. The explicit current policy
permits customer-editable intake fields and accuracy attestations on that basis;
it grants no operator review, telephony, runtime or tool-management permissions.
Stronger identity verification requires a separate approved policy/integration.

Tokens use `secrets.token_urlsafe(32)` (256 random bits); grants store SHA-256
digests only. Single-use exchange locks the grant and creates a fresh opaque,
hashed customer session secret. Expiry uses the earlier grant/session deadline.
The browser's previous customer session is revoked on a new exchange.

Each session binds one project, claim, grant and immutable generation. Resend
creates a successor grant, increments generation, revokes the previous grant and
all its sessions, and clears its queued delivery secrets. A unique predecessor
constraint prevents branching rotations. Resending an already superseded grant
returns `409 claim_grant_superseded`; use its latest successor. Separate initial
grants are independent and must be revoked individually.

Explicit revoke immediately blocks subsequent customer API requests and the next
SSE authorization poll. It cannot recall a message already submitted externally.
Recovery is deliberately operator-mediated: the public endpoint always returns
generic instructions and never looks up arbitrary numbers or sends anonymously.

## HTTP and browser security

- Fixed `POST /v1/customer/access/exchange` receives the token in a body.
- Initial link: `<CUSTOMER_PUBLIC_ORIGIN>/claims/access#token=<credential>`.
- The entry page captures once (including React Strict Mode), immediately removes
  the fragment with history replacement, and requires an explicit exchange click.
- GET/link-preview requests do not consume a grant.
- Session cookie: HttpOnly, SameSite Strict, production Secure, path `/v1/customer`.
- CSRF cookie is readable; mutations require its matching `X-CSRF-Token` digest
  and the exact configured browser Origin. Nonlocal/in-production insecure
  customer cookies fail closed.
- Field/attestation writes also require `X-Claim-Context` equal to the session's
  bound claim. This is a consistency guard, never an authorization selector. It
  prevents an old tab from writing its draft after another tab exchanges access
  for a different claim.
- Tokens never appear in API paths/query strings, ordinary management responses,
  job payloads, SSE or application logs. Request validation hides submitted values.
- Customer responses omit staff actors, organization/project administration,
  provider identifiers, confirmation proofs and staff-only field values.
- Access pages use no-referrer/no-store headers and normal escaped React rendering.
- Source IP uses the actual API peer, never arbitrary forwarding headers. Behind
  the same-origin proxy this conservatively groups callers at the proxy address;
  configure edge limits and the IP limit for the actual deployment. Additional
  limits bind authenticated sessions or hashed link credentials. Recipient
  cooldown and global/channel monetary reservations are durable.

Staff JWTs and their existing guard remain intact. Only the exact customer entry
and current-claim routes bypass the staff guard; customer API calls bypass its
staff-token interceptor. Neither exception grants backend staff authorization.

## APIs

Existing staff APIs remain under `/v1/projects/{project_id}/claims` with their
original DTOs, revisions, role checks and Idempotency-Key requirements.

Additional staff suffixes under `/claims/{claim_id}`:

| Method | Suffix | Behavior |
|---|---|---|
| GET | `/live-snapshot` | Staff canonical snapshot, permissions and watermark |
| GET | `/events` | Bearer-authenticated metadata SSE |
| POST | `/access-links` | Create hashed grant and atomically enqueue delivery |
| GET | `/access-links` | Latest 100 sanitized grant records |
| POST | `/access-links/{grant_id}/revoke` | Idempotent audited revocation |
| POST | `/access-links/{grant_id}/resend` | Rotate and enqueue replacement |
| GET | `/notifications` | Latest 100 sanitized notifications |
| GET | `/notifications/{id}` | Normalized status; no secret/destination/provider ID |

Link creation/resend body: `channel`, `expected_claim_revision`, `reason`,
`consent_reference`. Revoke body: `reason`. Writes require Idempotency-Key;
fingerprints include the staff actor, action, target and typed body. Replays
return the same identifiers with current sanitized delivery/grant metadata.

Customer endpoints derive scope from the authenticated cookie:

| Method | Path | Contract |
|---|---|---|
| POST | `/v1/customer/access/exchange` | `{token}`; sets new cookies |
| GET | `/v1/customer/claim` | Customer-safe canonical snapshot and watermark |
| GET | `/v1/customer/claim/events` | Cookie-authenticated SSE |
| PATCH | `/v1/customer/claim/form/fields/{id}` | Existing typed FieldUpdate |
| POST | `/v1/customer/claim/form/fields/{id}/not-applicable` | Expected form/field revisions |
| POST | `/v1/customer/claim/attestations` | Field ID, expected form/field revisions, `text_version: customer-accuracy-v1` |
| POST | `/v1/customer/access/logout` | Revoke current session, clear cookies |
| POST | `/v1/customer/access/recovery` | Generic operator-mediated recovery instructions |

Authenticated customer mutations require CSRF; field/attestation mutations also
require Idempotency-Key and X-Claim-Context. Unknown fields/invalid typed values
return sanitized 422. Stale writes return 409 with a customer-safe snapshot.
Idempotency collisions return 409. Forbidden fields/review return 403. Invalid,
used, revoked and expired valid-shaped credentials return a generic 401. Malformed
request shapes return sanitized 422. Missing configuration returns 503; admission
or budget limits return 429. Customer APIs accept no scope-changing identifiers.

Customer operation receipts are separate from private staff receipt retrieval.
They preserve session-specific idempotency. Historical receipts may be older than
current state; clients reload canonical state and never overwrite newer revisions.

## Form state, progress and attestation

The pinned schema drives typed string/date/enum/boolean/integer/money/null input.
Money stays decimal text. Client integer entry rejects unsafe numeric conversion
rather than silently rounding. Backend validation remains authoritative. Empty UI
input explicitly sends null to clear; invalid saves remain errors.

Draft state keeps edit-base field/form revisions separate from latest observed
server revisions. Live snapshots update clean fields and preserve dirty values.
Conflicts disable saving until the customer explicitly uses server state or
reviews and keeps their draft against the new base; keeping a draft is not saving.
Retries reuse an operation key until a genuinely new edit/action is chosen.

Customer attestations store the authenticated customer session, claim/project,
field, exact value hash, claim/form/field revisions, text version and server time.
Corrections and transitive dependency changes invalidate corresponding proofs in
the same transaction. Attestation does not change a field to operator-confirmed,
does not satisfy schema-v1 operator review, and cannot complete evidence groups.
LLM proposals retain their existing narrow capability and fencing checks.

Backend progress/requirements are displayed directly. Incomplete claims restore
through GET without creating a new attempt or starting a call. Terminal claims
are read-only. No customer route can complete/reopen a terminal claim.

## Durable events and replay

`claim_event_streams` holds a transactional counter per claim. `claim_events`
stores immutable metadata envelopes. ClaimService appends with its receipt before
the transaction commits; rollback removes both. A call-specific SQLAlchemy flush/
commit hook remembers intermediate call changes and appends after domain locks.
All existing writers serialize on organization authorization before aggregate
locks. Customer/staff live snapshots acquire that organization lock before
assembling claim/form/call state and the stream watermark. Stream-row locks follow
domain work. No provider I/O is performed with these locks held.

Envelope fields: `type=ClaimChanged`, `event_contract_version=1`, UUID `event_id`,
monotonic `sequence`, claim ID/revision, form revision, schema ID/version,
changed field IDs, change categories, UTC timestamp. No values or private receipts.
Call invalidations do not invent a form revision change. Event sequence is not
claim revision, schema version, turn sequence, business attempt or runtime ID.

Snapshot watermark closes the initial-load/subscription race. SSE accepts
Last-Event-ID or validated `after`, replays at most 100 rows per poll and sends
heartbeats. Each database operation finishes before yielding. Durable connection
reservations cap streams per principal across processes; reservations expire after
maximum stream lifetime. Every poll rechecks authorization. Expiry/revocation
emits `access-expired` and ends the stream. Old/future cursors emit `resync`.

Browser clients ignore duplicate/older sequences; changes/gaps trigger canonical
reload and reconnection from its watermark. They also renew finite-lived streams.
Staff uses fetch streams with bearer headers, never JWT query strings. Customer
traffic uses a fixed same-origin Next route proxy; it strips staff Authorization
and forwards only customer cookies/CSRF/context/idempotency/cursor headers.

Retention defaults to seven days. Writes/polls prune old rows for the claim; the
background maintenance pass also prunes up to 5000 expired events/rate buckets per
pass, including inactive claims. Stream watermarks survive pruning. Keep the
background service running. PostgreSQL NOTIFY and LiveKit are not replay stores.

## Messaging, encryption and jobs

Provider-neutral Message/Accepted/SendFailure contracts support SMS and WhatsApp,
lookup and callback verification. Twilio uses the installed HTTP client and its
documented REST interface; no second dialer or Twilio SIP messaging assumption.
FakeMessaging exists only in tests, injected into worker execution, never selected
by a public API or production configuration.

Grant digests cannot reconstruct delivery tokens. Notification records therefore
hold short-lived Fernet authenticated ciphertext. `cryptography` is a direct API
dependency (locked 50.0.2). `MESSAGING_KEYS` maps key IDs to externally managed
Fernet keys; `MESSAGING_KEY_ID` selects new encryption. Keep old keys until pending
payloads expire/finish. Missing/invalid/decryption keys fail closed. Never reuse
the staff JWT secret. No homemade encryption or plaintext fallback exists.

Job payload: notification ID + immutable generation only. Explicit
`claim_notification` routing excludes generic consumers and prevents generic job
cancellation/retry from bypassing the domain protocol. Drain older worker binaries
before enabling a new job kind during deployment.

Dispatch checks job ownership/generation, actor authorization, grant state/expiry,
destination policy and budget. It commits a unique attempt/intent before network
I/O, rechecks authorization/revocation immediately before sending, then settles
under the same lease fence. A lost lease cannot publish a stale result.

An explicit provider rejection such as 429 may retry with bounded attempts and
backoff; a timeout/5xx/crash after possible acceptance becomes uncertain. A durable
intent is never automatically sent again. Restart/duplicate jobs reconcile or
monitor only. A provider ID enables lookup. After the delivery observation deadline,
the record remains unknown/unverified with an error code; maintenance does not
create an endless chain of monitor jobs. Escalate with provider evidence or rotate
access explicitly, never assume a lost response means no external side effect.

Notification queued, accepted, sent, delivered, read, failed, cancelled and
uncertain remain distinct. Revocation before intent cancels queued delivery;
revocation during intent preserves uncertainty and later actual delivery evidence.
An old delivered message never restores a revoked credential's access.

Ciphertext is removed on acceptance, uncertainty, final failure, cancellation or
revocation; expired-grant material is removed during background maintenance.
Retained hashes/audit records do not constitute a regulated retention policy.

Twilio callback: `POST /v1/webhooks/messaging/twilio?attempt=<opaque UUID>`.
Validate the full configured canonical HTTPS URL/form signature, AccountSid,
attempt/message correlation, bounded form shape and exact query. Persist
deduplicated evidence before 204. Callbacks may precede the send response; monotonic
status handling prevents late sent/accepted events from undoing delivered/read.
Provider acceptance is not proof of device delivery or customer access.

SMS content contains only a generic explanation and secure link. WhatsApp always
uses the configured approved ContentSid; its variable 1 must accept the full secure
URL. The ContentSid selects the approved template/language; do not assume a free-form
24-hour window. Validate fragment link behavior and sender/template approval in
controlled real-device acceptance. No claim details are put into message text.

## Configuration (values intentionally omitted)

| Purpose | Keys |
|---|---|
| Access | CUSTOMER_PUBLIC_ORIGIN, CUSTOMER_COOKIE_SECURE, CUSTOMER_LINK_SECONDS, CUSTOMER_SESSION_SECONDS |
| Admission | CUSTOMER_REQUESTS_PER_MINUTE (per principal), CUSTOMER_IP_REQUESTS_PER_MINUTE (per actual peer/purpose) |
| Events | CLAIM_EVENT_RETENTION_SECONDS, CLAIM_STREAM_POLL_SECONDS, CLAIM_STREAM_SECONDS, CLAIM_STREAM_CONNECTIONS |
| Encryption | MESSAGING_KEYS (JSON ID→Fernet secret), MESSAGING_KEY_ID |
| Activation | MESSAGING_ENABLED (false), MESSAGING_PROVIDER (twilio), MESSAGING_CHANNELS |
| Recipient policy | MESSAGING_DESTINATIONS (exact E.164→verified country), MESSAGING_ALLOWED_COUNTRIES |
| Cost | MESSAGING_RESERVE_MICROUNITS, MESSAGING_DAILY_BUDGET_MICROUNITS, MESSAGING_CHANNEL_BUDGET_MICROUNITS |
| Delivery | MESSAGING_COOLDOWN_SECONDS, MESSAGING_MAX_ATTEMPTS (1–3), MESSAGING_DELIVERY_SECONDS |
| Twilio send | TWILIO_ACCOUNT_SID, TWILIO_API_KEY_SID, TWILIO_API_KEY_SECRET, TWILIO_SMS_SENDER |
| Twilio verification | TWILIO_AUTH_TOKEN, MESSAGING_CALLBACK_URL (fixed HTTPS path, no query) |
| WhatsApp | TWILIO_WHATSAPP_SENDER, TWILIO_WHATSAPP_CONTENT_SID |
| Dashboard proxy | CUSTOMER_API_BASE_URL (server-only upstream); existing NEXT_PUBLIC_API_BASE_URL for staff |

Budget reservations are conservative admission controls, not verified tariffs.
Configure independent provider account spending limits and destination permissions.
Use HTTPS and deploy SSE without proxy buffering. Keep encryption/provider secrets
out of NEXT_PUBLIC variables. No environment file was changed by this implementation.

## Migrations and later operator deployment

Linear source chain: 0030 → 0031_claim_domain → 0032_claim_telephony →
0033_claim_events_access → 0034_claim_notifications. No historical migration was
rewritten. 0033 adds streams/events, grants/sessions, attestations/customer receipts,
rate buckets and stream reservations. 0034 adds notification requests, attempts,
callback evidence and audited commands. Composite claim/project/session/grant
constraints protect ownership; sequences, attempt numbers, digests, provider IDs
and request keys have appropriate uniqueness.

The actual development database remains 0030. Later, only after backing up and
deliberately confirming the intended Docker database on host5433, an operator can
run from the repository root:

```powershell
uv run --no-sync --env-file .env python -m xymphony_api.migrate
Set-Location apps/api
uv run --no-sync --env-file ../../.env alembic current
```

These deployment commands were NOT executed against development during this task.

## Frontend ownership and manual validation

Current main does not contain Person 2's prototype at local ref09749fa. No branch
was checked out/merged/modified. New isolated routes are `/claim-management`,
`/claim-management/[claimId]`, `/claims/access`, `/claims/current`. Shared changes
are limited to a Claims navigation link, exact customer guard/interceptor exclusions,
customer privacy headers and proxy. Person 2 can reuse the typed client, draft
reducer and schema form; coordinate one eventual navigation/route consolidation.
There is no duplicated demo claim store and no claim-bound LiveKit UI dependency.

`tests/manual/claims_browser_server.py` creates a new retained local test database,
applies migrations only there, disables voice/live messaging/calling, and seeds
public disposable fixtures. Its local `/browser-fixture` link is a test-only
delivery substitute, never a production route or proof of message delivery.

From separate root/dashboard PowerShell terminals for isolated browser acceptance:

```powershell
.venv/Scripts/python.exe -B tests/manual/claims_browser_server.py
# Separate terminal in apps/dashboard:
$env:NEXT_PUBLIC_API_BASE_URL='http://localhost:8002'
$env:CUSTOMER_API_BASE_URL='http://127.0.0.1:8002'
npm run dev -- --webpack --port 3002
```

The deliberately public local fixture account is defined in that test script.
Never reuse it outside the freshly created local test database. Open the fixture
page locally, follow its link, explicitly exchange, edit/save/refresh. Sign in as
fixture staff, open the same claim, edit while a customer draft is dirty, resolve
the conflict explicitly, attest, then revoke access and verify content disappears.
No background sender is needed for this browser test.

Verified browser actions: isolated staff sign-in and actual registration; customer
exchange, typed schema loading, save, refresh persistence, real SSE conflict
delivery, preserved draft, explicit reconciliation, separate attestation, grant
revocation and removal of customer content. Browser console error checks were empty.

## Controlled real-provider acceptance (not executed)

1. Confirm recipient consent, country permissions, authorized sender and independent
   budget. Use an explicitly approved test recipient; never an arbitrary form value.
2. Configure HTTPS customer origin/callback, dedicated encryption keys and SMS
   messaging credentials. Verify signatures behind the actual deployment proxy.
3. Start the background worker after deliberate migration/deployment. Explicitly
   activate messaging for the controlled test only.
4. Request one SMS through staff UI. Verify queued→accepted separately from device
   receipt/delivered callback. Open, exchange, refresh/edit, revoke and retry access.
5. Configure approved WhatsApp sender/ContentSid/language and full-URL variable.
   Repeat using the actual template and device; verify link fragment preservation,
   callback delivery/read behavior and rotation of the old credential.
6. Exercise provider rejection and an ambiguous timeout in a controlled sandbox.
   Verify there is no blind resend and no revoked link regains authorization.

Account funding, coverage, templates and public callback reachability were not
validated. Real SMS, WhatsApp and M3 PSTN acceptance remain UNVERIFIED.

## Rollback and recovery limits

The `0034_claim_notifications` downgrade drops `claim_notification_events`,
`claim_notification_attempts`, `claim_notification_requests`, and
`claim_notification_commands`. This permanently removes callback evidence,
provider correlations, dispatch attempts, encrypted pending link payloads, and
the staff audit trail for link creation, rotation, and revocation. The `0033`
downgrade drops claim events/stream watermarks, customer grants and sessions,
attestations, customer idempotency receipts, admission buckets, and connection
reservations. Claim, form, call, and runtime tables from earlier migrations are
not dropped by these two downgrades, but customer links and event history are
lost. Treat these downgrades as destructive; do not use them as a routine
application rollback.

Prefer a forward fix. Before a production migration, take a consistent database
backup and verify it by restoring it into a separate disposable database, checking
the migration revision and row counts for claims, grants, sessions, attestations,
notification requests/attempts/events/commands, calls, and runtime associations.
Record the backup identifier and restoration result. The automated backup test
is evidence for its isolated fixture only; it is not a production recovery drill.

For an application rollback, first stop ingress for customer link mutations and
stop/drain all API and background workers that know about claim notifications.
Do not let older workers claim `claim_notification` jobs against a changed schema.
Inspect queued jobs, live leases, notification intents, provider identifiers,
callbacks, and customer grants before changing worker versions. Accepted,
delivered, read, failed, and uncertain attempts require reconciliation against
provider evidence. Never retry an uncertain intent as a new send. A database
restore cannot retract an SMS or WhatsApp message already accepted or delivered,
and restoring an older grant state cannot invalidate a link already exchanged
without a deliberate revocation/recovery action.

Keep every encryption key ID needed for pending ciphertext and backup recovery.
The selected key encrypts new delivery payloads; existing key IDs must remain
available until those payloads are resolved or expire. A database restore without
the matching keyring can make pending link delivery unrecoverable. Conversely,
restoring an old keyring alone does not restore provider delivery state.

After a planned restore or forward migration, verify `alembic current`,
`/v1/ready`, API and background-worker health, customer grants/session expiry,
pending notification jobs and their lease generations, callback reconciliation,
and representative claim/form/event rows. Resume workers only after application
and schema compatibility is confirmed. These are documented operational steps,
not a tested production rollback procedure; production backup restoration,
provider reconciliation, and old-worker compatibility have not been exercised.

## Remediation follow-up

Subsequent remediation preserves terminal notification states before current
staff authority checks, so historical provider delivery evidence is not rewritten
when an operator loses permission. Callback signature configuration is validated
independently from the outbound-send switch: sending remains disabled unless its
own configuration is enabled, while correctly signed callbacks can be recorded.
Customer snapshot reads now use the existing durable per-session and actual-peer
admission counters in addition to session/claim binding and the consistent
snapshot lock.

The staff link-management page stores only the pending, nonsecret request body
and idempotency key in per-tab `sessionStorage`. Ambiguous transport/server
failures replay the identical body and key, including its original claim
revision. A successful result clears the pending operation; a definite 4xx
rejection clears it so the next user action can fetch current state and create a
new operation. No bearer token, secure-link token, or destination is stored.

## Validation

Commands (root unless otherwise stated):

```powershell
.venv/Scripts/python.exe -m pytest tests/unit/api tests/unit/runtime tests/unit/tools tests/unit/runtime_worker tests/unit/realtime tests/integration/claims tests/integration/m3_regression -q --tb=short
.venv/Scripts/python.exe -m mypy
.venv/Scripts/python.exe -m ruff check .
git diff --check
.venv/Scripts/python.exe -B scripts/packaging-smoke.py
# apps/dashboard:
node --experimental-strip-types --test app/lib/claims-state.test.mjs app/lib/claims-proxy.test.mjs
npx tsc --noEmit
npm run lint
npm run build
```

Integration fixtures create fresh named local databases and preserve retained
sources. Backup tests drop only their own newly generated restore targets. No
development/native PostgreSQL database was migrated/reset. See final execution
results below; intermediate failing assertions were repaired and rerun.

### Execution results

| Check | Actual final result |
|---|---|
| Broad relevant Python suite above | 911 passed, 0 failed, 0 skipped, 21 upstream deprecation warnings; 93.08s |
| Focused delivery/access/config command | 48 passed, 0 failed/skipped, 3 upstream warnings |
| Node state/proxy tests | 8 passed, 0 failed/skipped; 2 module-type warnings |
| Full-project mypy | Passed, 211 source files |
| Ruff on changed/new Python | Passed; final inventory checked separately below |
| Repository Ruff | 48 pre-existing findings in 8 untouched files; independently reproduced from HEAD |
| TypeScript | `npx tsc --noEmit` passed |
| Dashboard ESLint | 0 errors; 1 pre-existing warning in agent voice page |
| Production builds | Host Next build and Webpack build passed; dashboard Docker Webpack build passed |
| Python Docker image | Frozen-lock build passed with cryptography dependency |
| Container smoke | Fresh isolated migration/vector, API/background/voice health, non-root users, dashboard standalone, graceful worker registry shutdown all passed |
| Backup/restore | Existing embedding-dependent regression and new claim-access pg_dump/pg_restore passed within broad suite |
| Migration graph | Single head0034, parent0033, parent0032 |
| Git diff/source whitespace | Passed |
| Configured-secret scan | No configured secret values found in changed/new files |
| Browser | Registration, secure exchange, save/refresh, live conflicts, explicit draft resolution, attestation, revocation, logout verified on isolated PostgreSQL |
| Real messaging/PSTN | UNVERIFIED; no real messages/calls attempted |

The independent follow-up reran the relevant claims/runtime/telephony test suite
after the remediation; see the current execution record below.

Intermediate failures fixed before final validation included the old exact-head
assertion, a retry-state name exceeding its column length, duplicate rotation
lineages, and test admission subjects shared between fixtures. Browser work found
and fixed Strict Mode token capture, conditional not-applicable controls, revocation
clearing, and clean proxy stream termination after an upstream restart.

The initial dependency synchronization encountered a OneDrive permission failure
while removing existing scikit-learn files. Editable workspace packages and the
locked scikit-learn installation were repaired with targeted installs. An initial
legacy backup run then observed a Windows Application Control SciPy DLL import
failure. No protection was disabled and no application embedding fallback was
added. An independent real embedding initialization subsequently returned384
dimensions, and the final full regression (including real embedding backup/restore)
passed. This is not a claim that future Windows policy/cache failures are impossible.
The lockfile diff adds cryptography only, without upgrading unrelated dependencies.

### Independent audit remediation validation (2026-10-16)

| Check | Actual result in the remediation run |
|---|---|
| Relevant Python suite (`tests/unit/api`, `runtime`, `tools`, `runtime_worker`, `realtime`, `integration/claims`, `integration/m3_regression`) | **915 passed, 0 failed, 0 skipped; 21 upstream deprecation warnings; 95.06s** |
| Focused terminal-state, authorization, snapshot admission, idempotency and callback regressions | **5 passed; 3 upstream warnings** |
| Dashboard state, customer proxy and operation-identity tests | **11 passed, 0 failed/skipped; 3 Node module-type warnings** |
| Mypy | **Passed, 211 source files** |
| Ruff on changed Python modules/tests | **Passed** |
| TypeScript (`npx tsc --noEmit`) | **Passed** |
| Dashboard ESLint | **0 errors; 1 existing warning in the unrelated agent voice page** |
| Dashboard production build | Not run; typecheck/lint and focused browser-proxy tests covered the changed frontend integration. |
| Development DB | Remained at `0030_response_feedback`; no migration applied. |

The final Python run used the claims test fixture's newly created, uniquely named
database on the existing Docker PostgreSQL host port 5433. The fixture first
verifies that target and `vector` availability, migrates that isolated database,
and retains it. Backup tests create and drop only generated restore targets after
checking their test-only names. The development database was read-only inspected.
An earlier run found the new idempotency test was correctly blocked by the
recipient cooldown; the fixture was corrected to age only its own test
notification, then the final full suite passed.

### File inventory for this milestone

New backend files under `apps/api/src/xymphony_api/claims/`:
`access_config.py`, `access_models.py`, `customer_access.py`, `events.py`,
`streams.py`, `messaging.py`, `notification_models.py`, `notifications.py`,
`notification_jobs.py`.

New route files under `apps/api/src/xymphony_api/routes/`:
`customer_claims.py`, `claim_notifications.py`, `messaging_webhooks.py`.

New migrations: `apps/api/alembic/versions/0033_claim_events_access.py` and
`0034_claim_notifications.py`.

New dashboard files:

- `apps/dashboard/app/claim-management/page.tsx`
- `apps/dashboard/app/claim-management/[claimId]/page.tsx`
- `apps/dashboard/app/claim-management/[claimId]/link-management.tsx`
- `apps/dashboard/app/claims/access/page.tsx`
- `apps/dashboard/app/claims/current/page.tsx`
- `apps/dashboard/app/claims/components/claim-form.tsx`
- `apps/dashboard/app/lib/claims.ts`
- `apps/dashboard/app/lib/claims-state.ts`
- `apps/dashboard/app/lib/claims-state.test.mjs`
- `apps/dashboard/app/lib/claims-proxy.test.mjs`
- `apps/dashboard/app/v1/customer/[...path]/route.ts`

New tests: `tests/unit/api/test_customer_access_config.py`,
`tests/integration/claims/test_customer_delivery.py`, `test_access_backup.py`,
`test_backup_regression.py`, and `tests/manual/claims_browser_server.py`.
New documentation: this file.

Modified shared/pre-existing files for this milestone:

- `apps/api/src/xymphony_api/claims/contracts.py`: customer actor metadata.
- `apps/api/src/xymphony_api/claims/service.py`: atomic invalidations.
- `apps/api/alembic/env.py`: additional model registration.
- `apps/api/pyproject.toml`, `uv.lock`: encryption dependency.
- `apps/api/src/xymphony_api/main.py`: new routes.
- `apps/api/src/xymphony_api/jobs.py`: explicit notification routing.
- `apps/api/src/xymphony_api/routes/jobs.py`: domain cancellation guard.
- `apps/api/src/xymphony_api/routes/health.py`: new exact migration head.
- `apps/runtime-worker/src/xymphony_runtime_worker/background.py`: handler and maintenance.
- `apps/dashboard/app/components/auth-guard.tsx`: exact customer route/token isolation.
- `apps/dashboard/app/components/dashboard-shell.tsx`: Claims navigation entry.
- `apps/dashboard/next.config.ts`: customer privacy headers.
- `scripts/packaging-smoke.py`: exact migration head.
- `tests/integration/job_helpers.py`: generic consumer assertions exclude dedicated paid jobs.
- `tests/integration/test_backup_restore.py`: attested fresh source support and new-table restoration assertions.
- `tests/integration/test_m4_migrations.py`, `tests/integration/claims/test_claims.py`: current head expectations.

Other dirty M3 files predate this milestone and were preserved. No development
database migration, environment-file edit, real message/call, paid provisioning,
branch/ref mutation, commit or push occurred. Local acceptance processes were
stopped after testing; uniquely named test databases were retained.

## M6/M7 follow-on contract

The subsequent source migration is `0035_claim_review_evidence`. Final review,
private evidence, scan/review decisions, customer final intake confirmation and
PDF exports now extend these same claim/customer/event boundaries. See
[M6/M7 architecture and validation](insurance-claims-m6-m7.md). The earlier M4/M5
validation record above remains historical. M6/M7 do not establish real messaging,
carrier or malware-scanner acceptance, and the development database remains
unmigrated. Deploy the matching API, background worker and migration chain together.
