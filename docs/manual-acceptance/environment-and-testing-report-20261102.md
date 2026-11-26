# Environment and maximum safe testing — 2026-11-02

## Status and repository

**PARTIALLY READY.** Local application operation is PASSED. Live authentication,
voice, SMS, physical capture and durable operational submission are REQUIRES
APPROVAL, not passed. No provider operation was executed. No production config,
agent mapping, database schema or dependency version was changed.

Acceptance worktree only for development/service execution:
`C:\Users\risha\AppData\Local\Xymphony-Voice\worktrees\voice-claim-acceptance`.
Detached HEAD remains `ac97b37c66188424d966409fcee4769d8acc2c40`.
Starting state: 9 modified tracked files, 4 untracked files, empty index and
four recovery stashes. Existing pending changes remain. No staging/commit/push.

## Environment discovery and actual loading

Discovery checked root/API/dashboard/runtime-worker directories for `.env*`.
Acceptance root contains `.env`, `.env.example`, `.env.production.example`;
no `.env.local`, `.env.development`, `.env.test` or app-specific env file was
found there. Examples are documentation, not loaded profiles. No duplicate
definitions were found in the initial acceptance `.env`.

The first presence check correctly found no credentials in acceptance root,
but did not locate the user's intended project file. After the user's explicit
clarification, read-only inspection found credentials at
`C:\Users\risha\OneDrive\Desktop\xym-voice\Xymphony-Voice\.env`.
The parent `xym-voice\.env` does not exist. The original file was hash-checked
across the credential transfer and remained unchanged. No original application,
venv, Git state or migration was modified.

The acceptance launcher sets cwd to its root, loads that root `.env` with
`override=False`, then explicitly disables voice/calling/messaging/media/upload/
handoff unless an operator selects the provider profile. API `create_app`, voice
entrypoint and background entrypoint use `load_dotenv`; Settings classes read
`.env`. Process variables take precedence. Long-lived cached Settings require
reload after configuration changes; editing the original root cannot update
these independent processes. No secret-bearing provider key process override
was detected in the inspecting shell; OS child cached settings are not inferred
solely from that shell.

Only relevant nonempty credentials were transferred to ignored acceptance `.env`;
DB URL, safety gates and customer origins were preserved. `TWILIO_FROM_NUMBER`
is not a supported messaging setting; mapped to `TWILIO_SMS_SENDER` locally.
An atomic dotenv replacement briefly hit Windows Access Denied. Missing entries
were appended without overwriting existing entries; only the exact temporary
file created by that failed replacement was removed. No user file was deleted.

| Settings | Current local status | Limits of evidence |
| --- | --- | --- |
| `TWILIO_ACCOUNT_SID` | Present, loaded; AC +32 hex format valid | Authentication NOT TESTED |
| `TWILIO_AUTH_TOKEN` | Present, loaded; 32 hex lexical format valid | Authenticity/account match NOT TESTED |
| `TWILIO_SMS_SENDER` | Present, loaded; E.164 format valid | Ownership/SMS capability/route NOT TESTED |
| `TWILIO_API_KEY_SID`, `TWILIO_API_KEY_SECRET` | MISSING | Required by existing outbound adapter |
| `MESSAGING_CALLBACK_URL` | EMPTY/unconfigured | Requires approved reachable HTTPS endpoint |
| `MESSAGING_KEYS` / key ID | Generated acceptance-local Fernet key; cipher initialization PASSED | Only ignored local configuration; no provider request |
| Destinations/countries, reserve/day/channel budgets | Unconfigured; no recipient selected | BLOCKED, never invent a destination or approved spending |
| `MESSAGING_ENABLED` | Loaded false | Sending remains disabled |
| LiveKit URL/key/secret | Present, Settings reports configured | Reachability/TLS/authorization NOT TESTED |
| `ASSEMBLYAI_API_KEY`, `GROQ_API_KEY`, `SARVAM_API_KEY` | Present, loaded | Authentication, vendor quota/model permission NOT TESTED |
| `VOICE_ENABLED`, provider enablement | Safe/off; live LLM provider list empty | Deliberately not enabled by credential availability |
| `CUSTOMER_VOICE_VERSIONS` | Empty mapping | No eligible published acceptance version |
| `CLAIM_SCANNER_HOST` | Missing | Real scanner BLOCKED |
| Recording/STT-upload gates | False | No capture/upload/egress action |
| Database/auth/customer origin | Local acceptance profile retained | No credential values published |

Dashboard requires `NEXT_PUBLIC_API_BASE_URL` at build/dev configuration and
`CUSTOMER_API_BASE_URL` for its same-origin customer proxy. Next's standard
environment-file resolution differs from Python; the root Python `.env` is
not a substitute for explicitly supplied dashboard upstreams. Port 3000 points
to API 8000, port 3002 to fixture API 8002. No provider secret is forwarded as
a `NEXT_PUBLIC_*` variable. No frontend environment file was created.

## Services, isolation and safe reload

PostgreSQL container is healthy, host 5433. Read-only SQL verifies dedicated
`xymphony_test_acceptance_20261019` at `0037_claim_handoffs`, zero agents/versions,
and two active unexpired dispatcher leases before reload. Empty pending job
queue and no requested LiveKit room were checked before service work.
No development-database write or migration was run. Current architecture uses
PostgreSQL durable jobs/admission, not Redis; Redis health is NOT APPLICABLE.

Only identified acceptance processes were stopped/restarted. API process logs
now report `voice_enabled=false`, `livekit_configured=true`, Sarvam key present.
Voice/background Python launcher/runtime process pairs were identified by
command line/path and replaced once, with all external gates disabled. No
active provider work existed. Old process lease rows must expire/fence; they
are not remote provider cleanup evidence. Health recheck is recorded below.

The identified standalone dashboard was stopped for build (Windows locks its
working directory), then static/public artifacts copied into standalone output
and it was restarted on loopback 3000. Port-3002 dev dashboard stayed available.
No unrelated process was stopped and no public tunnel was created.

| Endpoint/process | Result |
| --- | --- |
| `http://127.0.0.1:8000/v1/ready` | PASSED, HTTP 200 after API reload |
| `http://127.0.0.1:8002/v1/ready` | PASSED, HTTP 200, independent synthetic fixture |
| `http://localhost:3000` | PASSED, HTTP 200 / standalone restarted after build |
| `http://localhost:3002/claims/access` | PASSED, HTTP 200 |
| Voice/background dispatch | Safe profile restarted; health verified at final check |

## Twilio implementation and offline acceptance

`claims/messaging.py:TwilioMessaging` validates live policy at construction,
uses API-key Basic auth to Twilio REST, bounded 15s send/10s lookup, no redirects.
429 is a known retryable rejection; transport timeout/5xx are uncertain outcomes,
not permission to create another send. Missing sender fails closed. Encrypted
outbox, operation fingerprints, intent/lease fencing, signed callback and
notification state are in existing notification service/job/model files.
There is no need to replace this integration or weaken credentials policy.

Callback: `POST /v1/webhooks/messaging/twilio?attempt=<UUID>`, form encoded,
bounded body/field count; exact configured HTTPS URL plus attempt is used for
signature validation with auth token. Account/message/attempt correlation and
monotonic callbacks protect state. Queued/accepted is not delivered.

Five mocked-delivery tests initially failed after credentials became available:
the fixture inherited a real account SID but its callbacks correctly used the
mock account identity. Fixed **test isolation only**: fixture explicitly clears
operator Twilio credentials and disables live messaging through monkeypatch.
New `test_mock_fixture_has_no_operator_provider_authority` checks all credentials
are empty and sending off. Existing signature/correlation assertions unchanged.
The adapter's MockTransport tests still exercise 201/429/500/400/timeout for SMS
and WhatsApp, exact body/template handling and uncertainty without any network.
Integration also covers duplicate jobs, callbacks before send response, lost
lease, revocation races, receipt replay after revisions, rotation and CSRF.

### India and proposed SMS

Current [Twilio India guidelines](https://www.twilio.com/en-us/guidelines/in/sms)
separate international ILDO traffic from domestic DLT traffic. Do not assume a
configured phone number proves India delivery. International route generally
does not require DLT; domestic route needs company/sender DLT registration and
applicable approved templates. Account eligibility/geo-permissions/trial verified
recipient restrictions must be checked for this account. No route is confirmed.

- Recipient: **not supplied; must not infer one**.
- Sender: configured, format valid; private value deliberately not printed.
- Exact adapter text: `Your claims assistance form is available securely: `
  followed by the approved generated one-claim URL. Full final body cannot be
  approved until a reachable customer origin and grant exist; never expose the
  grant token in this report.
- Count: propose one message; billable segments depend on final body/encoding.
- Callback: missing; use approved deployed HTTPS URL ending in the existing
  webhook path. No local public exposure/tunnel authorized here.
- Cost: unknown; account/country/segments/carrier fees not verified.
- Approval required before any authentication request or send. Proposed initial
  authentication scope, if API-key credentials supplied: one authenticated
  account read `GET /2010-04-01/Accounts/{AccountSid}.json`, no send; validate
  provider support/account permissions before execution. No such request run.
- Dispatch requires separate exact recipient, sender, full message, count,
  monetary ceiling, consent and callback/cleanup approval. Never drain existing
  fixture outboxes; use a reviewed isolated send scope. Ambiguous receipt loss
  requires operator investigation, not a new idempotency key.

## Other providers, mapping, voice and submission

AssemblyAI: supported local alias `universal-streaming` maps to SDK
`universal_3_5_pro`; explicit binding still needed. Shared five-start/minute
ledger, separate concurrency leases, one healthy streaming connection reused
across turns within a runtime (new starts are reserved only after failure or a
binding change),
zero SDK reconnect retries, cancellation quarantine/close evidence remain in
place. Offline tests cover admission, expiry, stale ownership and cleanup.
Groq SDK: 30s timeout, zero automatic retries; publish availability request 8s.
No effective token/context/model configuration exists without an agent.
Sarvam: code defaults Bulbul v4 Flash, `simran_en_customer`, `en-IN`, 16kHz mono
linear16, streaming; actual pinned speaker/pace must be approved. No automatic
paid retry. LiveKit server owns authorized rooms, tokens and dispatch; no live
room or provider connection was created. All live functional acceptance is
NOT TESTED even though keys now load.

Designated acceptance DB has no suitable published version. Prepare a synthetic
project/draft through existing agent APIs/UI, enable the approved claim tool,
review bindings/instructions and authorize the Groq publish-time model-list
request before publishing a test version. Then map actual project/version UUIDs
in `CUSTOMER_VOICE_VERSIONS` consistently. No IDs fabricated or production
versions/mappings changed. Customer cannot select arbitrary agent/version.

Explicit submission endpoint, current-revision/digest/CSRF/origin/ownership,
ended/settled voice and idempotent platform review receipt semantics remain
unchanged. Offline tests use synthetic providers/isolated SQL or outer rollback;
no operational durable submission was performed. An approved exact reviewed
synthetic snapshot is still required, not merely permission to click submit.

## Storage, validation, scanner feasibility

Claim evidence/private PDF bytes are stored under authorized DB records;
recordings use separately configured private storage/egress and are disabled.
No new object-storage service is necessary for current claim evidence. RAG
document ingestion is separate and must not be described as claim evidence OCR.
No OCR/automatic document-to-claim extraction path is implemented here.

PDF/PNG/JPEG validation, MIME/signature agreement, 5 MiB/file, 20 versions and
40 MiB/claim, strict bounded PDF objects/pages, encrypted/active PDF rejection,
image decoding and pixel/bomb limits are implemented. Operator review and
malware scan are separate from successful upload. Conditional upload remains
blocked until applicability is established; private downloads need current auth.

Fresh offline validation included `test_clamav_protocol_and_fail_closed_responses`
and active-PDF rejection. This tests protocol handling, not an installed scanner.
No scanner listener on 3310 or cached ClamAV image was found. Docker reports
about 6.4 GiB total memory, while host free memory was about 1.3 GiB during tests.
Official [ClamAV requirements](https://docs.clamav.net/manual/Installing/Docker.html)
recommend at least 3 GiB (4 preferred). Installing a new scanner/definition load
under current pressure risks the application, so it was not started. Supported
next setup is an isolated trusted ClamAV container/private TCP service after
adequate memory headroom is established; configure `CLAIM_SCANNER_HOST`, port,
timeout only when that service is real. Do not fake clean or disable validation.
Physical mobile camera/picker and actual scan verdict/download remain BLOCKED /
NOT TESTED; synthetic browser fields are not a scanner acceptance result.

## Validation and browser results

All commands from this worktree; Python is `.venv\Scripts\python.exe -B`,
frontend uses the installed Node 24 runtime. No dependencies were upgraded.

| Command | Actual result |
| --- | --- |
| `-m pytest tests/unit tests/integration/claims -q -p no:cacheprovider --tb=short --show-capture=no` | Initial run: 1,359 passed, 5 failed; mock account inheritance diagnosed and fixed; final rerun below |
| `-m pytest tests/reliability tests/acceptance/test_post_call_persistence.py tests/acceptance/test_claims_review_checkpoint.py -q -p no:cacheprovider --tb=short --show-capture=no` with explicit isolated reliability URL | PASSED: 48 tests, 11 warnings |
| `node --test app/lib/*.test.mjs` | PASSED: 87 tests |
| `npm exec tsc -- --noEmit --incremental false` | PASSED |
| `npm run lint` | PASSED: zero errors, one existing agent voice page effect warning |
| `npm run build -- --webpack` | PASSED: production output and TypeScript, 19 static pages |
| `-m mypy --no-incremental` | PASSED: 237 source files |
| `-m ruff check apps/api/src apps/runtime-worker/src packages tests --output-format concise` | PASSED before fixture edit; final recheck below |
| Broad `ruff format --check --output-format concise ...` | FAILED on existing formatting drift (37 files before touched fixture formatting); no blanket rewrite |
| `git diff --check` | PASSED; final recheck required after reports |

Browser this run: normal fixture link -> deliberate token exchange -> authorized
customer form and connected metadata SSE; saved fictional location and reload
retained its canonical value. Review guards and responsive measurement/evidence
are recorded at final check. No Start Claim/mic/real call/SMS/submission action.
Earlier staff list/detail, conditional evidence, validation and five viewport
checks are prior-run evidence, not rerun claims. Full live browser security and
physical-device testing are not asserted by component tests.

## Required user information and approvals

Missing: Twilio API-key SID/secret; approved sender/account route/trial info,
exact test recipient/consent, messaging allowlist/budgets and reachable
HTTPS customer/callback origins. These belong only in ignored local acceptance
configuration/private account interface. Do not paste keys into chat. Existing
provider credentials do not need re-entering; they still need authorized account
authentication/quota/billing checks and an approved published voice version.

Live voice, physical mic, provider authentication, exact SMS, operational durable
submission each need separate approval as specified in the consolidated plan.
No contact with real customers. No public exposure. No vendor balance/rate or
numeric cost is invented. Current keys being present is not live readiness.

## Files and Git safety

This task changes only `tests/integration/claims/test_customer_delivery.py`, this
new report, and the consolidated live plan, plus ignored acceptance `.env` and
generated local build artifacts. Existing frontend/test/docs work is preserved.
No backend/runtime production source, contracts, migrations, manifests or
lockfiles were changed this task. No original checkout file was modified;
the explicitly requested root environment was read only. Earlier integration
worktree and four recovery stashes were not altered. Nothing staged/committed/
pushed. Final tracked/untracked counts and test rerun are appended below.

## Final measured results

- **PASSED:** final combined unit/claims run: **1,365 passed, 29 warnings**,
  341.81s. This is 1,139 unit and 226 claims cases including the new regression.
  The initial 5 failures are resolved without changing callback authorization.
- **PASSED:** 48 reliability/rollback checks (counts can overlap other coverage);
  87 frontend cases; TypeScript, build, 237-file mypy and Ruff lint.
- **FAILED (pre-existing style drift):** broad formatter check; its 37-file
  pre-edit result is not hidden. Formatting the touched delivery fixture reduces
  that count; no global source reformat is performed.
- **PASSED:** current browser exchange, field save/reload, connected metadata
  stream and incomplete-submit guard (button disabled). Measured review document
  width did not exceed viewport at all five sizes: 375x812, 390x844, 768x1024,
  1366x768, 1920x1080. Evidence:
  `.venv/acceptance-evidence/environment-customer-review.jpg` (ignored).
- **NOT TESTED this run:** fresh staff login/inspection (prior-run evidence),
  physical mobile camera/keyboard, completed real-scan/PDF flow, full interactive
  cross-customer/expired-link negatives. Corresponding offline cases are not
  represented as physical/browser acceptance.
- **BLOCKED:** generic parent integration suite against existing `xymphony_test`
  because its fixture truncates existing tables. Claims fixture reuses selected
  platform auth/health/migration cases against fresh retained isolated databases.
- **REQUIRES APPROVAL:** all live authentication, voice, microphone, messages
  and operational durable submissions. None was attempted.

Final tree is intentionally dirty: **10 modified tracked files and 5 untracked
files; zero staged**. This task's new tracked-source delta is only the delivery
fixture/test, plus the updated consolidated plan and this new report. Root
credentials were copied only to ignored acceptance `.env`; no real values were
added to the reports or tests. All four recovery stash identities are unchanged.
