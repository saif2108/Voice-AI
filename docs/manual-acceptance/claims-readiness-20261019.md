# Claims voice acceptance preparation — 2026-10-19

**Offline implementation follow-up (2026-10-26):** see
[voice reliability and customer intake handoff](voice-customer-intake-20261026.md).
This adds tested AssemblyAI lifecycle/start-budget safeguards and a customer
browser voice/review/submission integration. It does not accept live providers,
SMS delivery, acoustic quality, or production readiness. No existing acceptance
records, environment files, or safety gates were changed in that follow-up.

**Fresh technical review (2026-10-20):** see
[final audit](claims-final-audit-20261020.md) and
[exact commit/file inventory](claims-final-inventory-20261020.md).
That review reruns current tests; earlier results below remain dated evidence.

**Follow-up:** Groq compatibility and an opt-in post-call STT adapter have now been
validated offline. See [follow-up results](#follow-up-groq-post-call-stt-and-recording).
The original preparation results below remain historical; the follow-up updates
the earlier missing-adapter finding. No live generation/upload was authorized.

## Result and scope

**PARTIAL: local services/database are ready; real telephone acceptance is blocked.**
No real call, message, paid generation, audio upload, public tunnel or provider
enablement was performed. No account/claim was seeded. No database was created,
dropped, reset or truncated. Normal development DB was not migrated. No Git
synchronization, commit or push was performed. Existing user files were preserved.

Repository: `C:\Users\mdsai\OneDrive\Desktop\Xymphony voice\Xymphony-Voice`.
Branch `main`, HEAD `f71240d4fad38353f865d75a2236d7caf452b1d7`.
Initial user work: 29 tracked modifications / 121 untracked files. The preparation
adds only this document, a private-data-free sample PDF, an acceptance launcher
and launcher unit tests. It does not alter application/provider code or `.env`.

## Verified database isolation

The root `.env` continues to target normal DB `xymphony` at 127.0.0.1:5433.
The launcher derives the acceptance URL in child process memory only. It requires
local host port 5433 and psycopg, connects, then checks `current_database()` and
server port before migration/startup. Docker maps host 5433 to container 5432.
Both the Alembic explicit URL and settings URL point at the verified target.

| Database | Before | After |
|---|---|---|
| Normal `xymphony` | 0030_response_feedback, vector 0.8.6 | unchanged revision/extension |
| Existing `xymphony_test_acceptance_20261019` | no revision, 0 public tables, vector available but not installed | 0037_claim_handoffs, 85 public tables, vector 0.8.6 |

All 37 source migrations ran on the acceptance DB. Worker registration/heartbeats
are the only application rows added during startup. At final inspection: zero
users, zero claims, zero background jobs; two active worker process leases.

Do not run plain `alembic upgrade head` using root `.env`: that targets normal dev.
The migration configuration resolves through `apps/api/alembic/env.py::_url()`;
an explicit test URL can override settings. The new launcher sets both consistently.

## Current services and exact commands

Existing `xymphony-postgres` reused; healthy, host 5433. Native PostgreSQL on 5432
untouched. API, dashboard and both workers started in persistent tool sessions.
All application network listeners bind loopback only.

From repository root, each long-running command belongs in a separate terminal:

```powershell
Set-Location 'C:\Users\mdsai\OneDrive\Desktop\Xymphony voice\Xymphony-Voice'
docker compose ps postgres
# Only if stopped:
docker compose up -d postgres

# Read-only verification, not a service:
.venv/Scripts/python.exe -B scripts/acceptance-20261019.py check
# Already completed; do not repeat unnecessarily:
# .venv/Scripts/python.exe -B scripts/acceptance-20261019.py migrate

# Terminal API:
.venv/Scripts/python.exe -B scripts/acceptance-20261019.py api
# Terminal voice worker:
.venv/Scripts/python.exe -B scripts/acceptance-20261019.py voice
# Terminal background worker:
.venv/Scripts/python.exe -B scripts/acceptance-20261019.py background
# Terminal dashboard:
.venv/Scripts/python.exe -B scripts/acceptance-20261019.py dashboard
```

Do not start duplicates while these services remain running. The launcher refuses
worker startup when existing queued/running jobs or voice-room requests need
review. It never clears such records; use the actual job/session workflow.

Health:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/v1/health
Invoke-RestMethod http://127.0.0.1:8000/v1/ready
.venv/Scripts/python.exe -B scripts/acceptance-20261019.py health-voice
$LASTEXITCODE  # 0 expected
.venv/Scripts/python.exe -B scripts/acceptance-20261019.py health-background
$LASTEXITCODE  # 0 expected
(Invoke-WebRequest http://localhost:3000/login -UseBasicParsing).StatusCode
```

Verified: liveness `ok/database:not_checked`; readiness `ok/database:connected`;
worker probes exit 0; login HTTP 200. UI: http://localhost:3000.
API/OpenAPI: http://127.0.0.1:8000/docs.

Health/lease success does not prove an audible voice turn or carrier access.
Redis is not used by the application PostgreSQL job ledger. A future self-hosted
LiveKit/egress installation can require Redis; no Redis service was started.
Compose development currently contains PostgreSQL only. ClamAV, SIP and egress
are not provisioned by that file; no ClamAV image was present locally.

### Deliberate safe profile

The running launcher profile forces `VOICE_ENABLED`, `TELEPHONY_ENABLED`,
`MESSAGING_ENABLED`, `CLAIM_MEDIA_ENABLED`, `HANDOFF_ENABLED` false. This prevents
billable voice/call/message work during preparation. The voice process is registered
and healthy, but voice generation is intentionally disabled. It is not a failed
provider test. Local customer origin is http://localhost:3000; insecure customer
cookies are permitted only for this local development origin.

Staff browser API base is `NEXT_PUBLIC_API_BASE_URL=http://localhost:8000`.
Server customer proxy uses `CUSTOMER_API_BASE_URL=http://127.0.0.1:8000`.
The public variable is embedded at Next build/dev startup; restart when changing it.
The customer proxy falls back to the public API variable, then localhost:8000.
Your phone cannot use this computer's localhost URLs for delivered links.

### Stop/restart

Use Ctrl+C in each service's terminal, allow worker drain, then check ports/leases.
For sessions launched by Codex, ask it to stop its four acceptance sessions; do not
kill unrelated Python/Node or PostgreSQL services. To inspect port owners locally:

```powershell
Get-NetTCPConnection -State Listen | Where-Object LocalPort -In 3000,8000 |
    Select-Object LocalAddress,LocalPort,OwningProcess
```

Only after verifying a listed PID belongs to this acceptance process, an operator
may use `Stop-Process -Id <verified-process-id>` if graceful Ctrl+C is unavailable.
Do not stop Docker/native PostgreSQL merely to stop the dashboard/API.

For these specific Codex-launched process trees, the following is an emergency
stop fallback (not executed). It checks role/command before terminating the whole
tree, including npm/Next children. Prefer graceful terminal Ctrl+C so workers drain:

```powershell
$started = @(
    @{ Id = 6336; Role = 'api' },
    @{ Id = 7328; Role = 'voice' },
    @{ Id = 31556; Role = 'background' },
    @{ Id = 36328; Role = 'dashboard' }
)
foreach ($entry in $started) {
    $process = Get-CimInstance Win32_Process -Filter "ProcessId=$($entry.Id)"
    $pattern = 'acceptance-20261019\.py ' + $entry.Role + '(\s|$)'
    if ($process.Name -eq 'python.exe' -and $process.CommandLine -match $pattern) {
        taskkill.exe /PID $entry.Id /T /F
    } else {
        Write-Host "Skipped stale/unrecognized PID $($entry.Id)"
    }
}
```

PIDs apply only to this run; re-identify them after a restart. This does not delete
records/files, but forced worker termination can leave leases until expiry.

## Tests actually run

From repository root:

```powershell
.venv/Scripts/python.exe -B -m pytest -p no:cacheprovider tests/unit/api/test_claim_form_engine.py tests/unit/api/test_claim_lifecycle.py tests/unit/api/test_claim_documents.py tests/unit/api/test_customer_access_config.py tests/unit/api/test_call_recording_adapter.py tests/unit/api/test_handoff_provider.py tests/unit/realtime/test_livekit_sip_adapter.py -q --tb=short
# 101 passed, 1 pypdf deprecation warning
.venv/Scripts/python.exe -B -m pytest -p no:cacheprovider tests/unit/runtime tests/unit/runtime_worker tests/unit/realtime tests/unit/tools -q --tb=short
# 634 passed (some realtime tests overlap the focused run)
.venv/Scripts/python.exe -B -m pytest -p no:cacheprovider tests/unit/test_acceptance_20261019.py -q --tb=short
# 6 passed; endpoint/actual DB identity guards, forced disabled gates,
# and refusal of nonempty unversioned migration target
.venv/Scripts/python.exe -B -m ruff check --no-cache scripts/acceptance-20261019.py tests/unit/test_acceptance_20261019.py
# Passed
git diff --check
# Passed; existing line-ending notices only
```

From `apps/dashboard`:

```powershell
node --experimental-strip-types --test app/lib/claim-operation.test.mjs app/lib/claims-state.test.mjs app/lib/claims-proxy.test.mjs app/lib/call-history.test.mjs app/lib/handoff-state.test.mjs
# 22 passed; Node module-type warnings
npx tsc --noEmit --incremental false
# Passed
npm run lint
# 0 errors, 1 existing agents/[id]/voice/page.tsx:110 warning
npm run build -- --webpack
# Passed in the actual repository, including claims/customer/supervision routes
```

Do not add the test counts together as distinct tests: runs overlap. No test
assertion failed. An initial launcher lint formatting failure was corrected and
the final lint passed. No existing production defect was established or patched.

Integration/browser harnesses were inspected but NOT executed: their fixtures
create databases and some migration tests drop their own temporary DBs. This
request prohibits database creation/deletion without additional authorization.
They must not be redirected at the acceptance DB or shared dev DB to bypass that
restriction. No authenticated browser journey or microphone test was claimed.
HTTP smoke checks also passed for dashboard `/login`, `/claim-management`,
`/claim-supervision`, `/claims/access` (200), while unauthenticated claims API
access returned 401. Page HTTP 200 is compilation/routing evidence, not a claim
that authenticated controls were exercised in a browser.

## Provider checks: presence versus actual evidence

Only read-only provider requests were made; no audio/text generation or uploads.

| Provider | Evidence | Remaining gap |
|---|---|---|
| LiveKit | Room-list and outbound-trunk-list authorized; 0 rooms, 0 outbound trunks | Carrier/trunk/caller number absent; actual media untested |
| Groq | Models GET HTTP 200; `openai/gpt-oss-20b` and `openai/gpt-oss-120b` listed | Actual generation/tool behavior not tested |
| Groq Llama | `llama-3.3-70b-versatile` and `llama-3.1-8b-instant` not listed | Do not choose these for this account without new verification |
| AssemblyAI | Transcript-list GET HTTP 200 | Streaming/model/concurrency and actual recognition untested |
| ElevenLabs | Voices GET HTTP 200, configured voice included among 21 voices | Account/model-list reads HTTP 401; model endpoint reports `missing_permissions`; actual synthesis untested |

The ElevenLabs result is a permission limitation on those read endpoints, not
proof the key cannot synthesize. Confirm the key's text-to-speech permission and
voice/model entitlement in the console. Do not regenerate the key automatically.

## M1–M10 status

| Milestone | Locally established / source implementation | External/manual acceptance |
|---|---|---|
| M1 domain | Source schema migrated on verified empty acceptance DB | UI registration still manual |
| M2 lifecycle/forms | Focused engine/lifecycle tests passed; revisions/conditions implemented | Multi-browser corrections and progress manual |
| M3 runtime/calls | Runtime/worker/SIP adapter tests passed; real SIP adapter present | No trunk, no call made |
| M4 real-time UI | Node state/proxy tests and build/typecheck passed | Live call-to-form synchronization untested |
| M5 links/messaging | Hashed access, encrypted outbox, Twilio adapter in source | Twilio/origin/callback configuration missing |
| M6 review/PDF | Real renderer source and unit document tests; compiled UI | Full confirmed claim/PDF flow untested here |
| M7 evidence | Validation tests passed; harmless sample validated | Real scanner missing; never fake clean |
| M8 media | Recording/consent and egress adapter; opt-in batch STT added in follow-up | Egress/storage missing; actual recording and batch STT remain unverified |
| M9 indicators | Runtime transcript English lexical cues; supervisor source/UI | Real-call provenance/metrics manual; no acoustic emotion |
| M10 takeover | State/UI helpers and SDK adapter tests passed | No mapped operator or real operator leg |

## Manual prerequisites: obtain/configure without sharing secrets

Do not recreate the four existing AI/LiveKit accounts. Their keys remain in `.env`.

### Telephone calling (blocking)

1. Determine the test destination's actual country, applicable calling rules,
   permitted caller ID, available number type, tariffs and account restrictions.
2. Select a compatible SIP carrier based on those facts, not a guessed country.
   LiveKit uses a generic outbound trunk. Twilio Elastic SIP or another compatible
   carrier can supply it; existing Twilio messaging is a separate capability.
3. Provision an authorized caller number and carrier termination credentials.
4. Register that outbound trunk in the SAME LiveKit project as the existing keys.
5. Securely configure these names in the operator's environment/secret store:

   `TELEPHONY_TRUNK_ID`, `TELEPHONY_CALLER_ID`, `TELEPHONY_DESTINATIONS`
   (exact E.164-to-ISO-country JSON map), `TELEPHONY_ALLOWED_COUNTRIES` (JSON list),
   `TELEPHONY_CALL_RESERVE_MICROUNITS`, `TELEPHONY_DAILY_BUDGET_MICROUNITS`,
   `TELEPHONY_CONCURRENCY`, `TELEPHONY_MAX_DURATION_SECONDS`,
   `TELEPHONY_RING_SECONDS`, `TELEPHONY_READINESS_SECONDS`,
   `TELEPHONY_CALLING_START_HOUR_UTC`, `TELEPHONY_CALLING_END_HOUR_UTC`.

6. Use one destination, concurrency 1, no automatic retry initially, short allowed
   duration, conservative reserves and independent provider spending limits.
7. Configure LiveKit signed webhooks at `/v1/webhooks/livekit` on separately approved
   reachable HTTPS infrastructure. No tunnel/public service was started here.
8. Only after explicit call/spending authorization, set `VOICE_ENABLED=true` and
   `TELEPHONY_ENABLED=true` in the operator-controlled service environment. Do not
   turn on messaging/recording/handoff incidentally.

Do not change the normal database URL. The launcher can retain explicitly supplied
provider settings with `--provider-config` while still pinning the acceptance DB:

```powershell
# MANUAL/BILLABLE opt-in only after prerequisites and authorization.
# Stop the currently running safe API/workers first; review pending jobs.
.venv/Scripts/python.exe -B scripts/acceptance-20261019.py api --provider-config
# Separate terminal, same approved process configuration:
.venv/Scripts/python.exe -B scripts/acceptance-20261019.py voice --provider-config
# Separate terminal:
.venv/Scripts/python.exe -B scripts/acceptance-20261019.py background --provider-config
```

This flag does not invent a trunk or enable gates itself. It retains actual
operator-supplied gates/origin/cookie settings. Supply them consistently in each
terminal. No generation is allowed during preparation; do not use Start Voice now.
The project polls PostgreSQL assignments; a separately registered LiveKit Agents
framework agent name is not a prerequisite of this custom worker architecture.

### SMS and WhatsApp (blocking for delivery)

Provision an appropriate Twilio sender with destination permissions/required
country registration. Configure `TWILIO_ACCOUNT_SID`, `TWILIO_API_KEY_SID`,
`TWILIO_API_KEY_SECRET`, `TWILIO_AUTH_TOKEN`, `TWILIO_SMS_SENDER`.
For WhatsApp: `TWILIO_WHATSAPP_SENDER`, `TWILIO_WHATSAPP_CONTENT_SID`.
The adapter supplies ContentVariables key `1` containing the full secure URL;
the approved template must be compatible with that exact substitution.

Configure `MESSAGING_KEYS` (Fernet key map), `MESSAGING_KEY_ID`,
`MESSAGING_DESTINATIONS`, `MESSAGING_ALLOWED_COUNTRIES`, `MESSAGING_CHANNELS`,
`MESSAGING_RESERVE_MICROUNITS`, `MESSAGING_DAILY_BUDGET_MICROUNITS`,
`MESSAGING_CHANNEL_BUDGET_MICROUNITS`, `MESSAGING_COOLDOWN_SECONDS`,
`MESSAGING_MAX_ATTEMPTS`, `MESSAGING_DELIVERY_SECONDS`,
`MESSAGING_CALLBACK_URL=https://<approved-api-host>/v1/webhooks/messaging/twilio`.
The callback base must not already contain a query; the application adds its
attempt parameter and verifies the exact external URL/signature.

Configure a reachable HTTPS `CUSTOMER_PUBLIC_ORIGIN`, exact API `CORS_ORIGINS`
and `CUSTOMER_COOKIE_SECURE=true`; keep the customer proxy correctly routed.
Link format is `/claims/access#token=...`; preview GET does not consume it.
Enable `MESSAGING_ENABLED` only after explicit messaging authorization. Twilio
API acceptance is not proof of recipient delivery. Staff queues links through
link management; no automatic conversational SMS trigger is assumed.

WhatsApp sandbox only supports its supplied templates; a custom claim-link
template requires an appropriately registered sender. Country-specific SMS
sender/registration rules must be checked for the actual recipient country.

### Evidence, recording, transcripts, takeover

* ClamAV: provision trusted private TCP INSTREAM service; set
  `CLAIM_SCANNER_HOST`, `CLAIM_SCANNER_PORT`, `CLAIM_SCANNER_TIMEOUT_SECONDS`.
  Scanner unavailable means unavailable, never clean. No scanner was installed.
* Recording: provision LiveKit Egress and a shared private filesystem. Configure
  `CLAIM_MEDIA_ROOT` (absolute, private, no symlink/junction ancestors),
  `CLAIM_MEDIA_EGRESS_ROOT` (same storage from egress),
  `CLAIM_MEDIA_RETENTION_DAYS`, `CLAIM_MEDIA_MAX_BYTES`. Explicit grant and
  `CLAIM_MEDIA_ENABLED` are required. Current adapter does not implement S3/cloud
  recording download. A Cloud account alone does not supply this shared mount.
* Post-call audio STT: an optional AssemblyAI batch adapter is now wired through
  media-job execution, with two explicit upload gates and durable submission
  checkpoints. Streaming STT remains distinct. Offline persistence/retry tests
  are described below; no actual external upload/recognition has been tested.
* Runtime transcript is available from committed messages, with honest provenance;
  it is not an audio retranscription. M9 uses English lexical cues, not acoustic
  emotion, fraud, credibility or claim-validity inference.
* Handoff: approved operator phone plus `HANDOFF_OPERATORS` staff-UUID-to-E.164 map,
  `HANDOFF_ENABLED`, `HANDOFF_WAIT_SECONDS`, `HANDOFF_JOIN_SECONDS`; optional
  `HANDOFF_ESCALATION_DURATION_SECONDS`, `HANDOFF_TOOL_FAILURE_THRESHOLD`.
  AI yields before inviting a separate operator SIP participant into the room.
  No browser operator join or automatic return-to-AI exists.

## Exact first-call preparation and operation

1. Open http://localhost:3000/login. Register a fresh disposable acceptance account
   through the actual UI. Normal dev credentials will not exist in this empty DB.
   Choose a local password; never send it or the returned JWT in chat.
2. Create an agent named `Claims Acceptance 20261019`. Creation currently starts
   with an OpenAI draft: explicitly change it to Groq before publishing.
3. Configure `openai/gpt-oss-20b` as the initial Groq candidate (listed by this
   account). It is not yet proven with generation/tools. Keep STT
   `assemblyai/universal-streaming`; configure ElevenLabs with the existing voice
   and an account-accessible model. Do not assume model-list read permission is
   necessary for synthesis or that synthesis permission is already proven.
4. Give instructions: collect synthetic motor-claim intake, ask one question at
   a time, propose only stated customer-editable facts using `propose_claim_fields`,
   never confirm/adjudicate, ask for clarification rather than inventing details.
5. Ensure draft tools include `{"tool_name":"propose_claim_fields","enabled":true}`.
   If not exposed in UI, use the existing authenticated PATCH endpoint below.
   Do not create a fake HTTP tool with this reserved name.
6. Save/publish. Record the actual published version ID and inspect its bindings.
   Read-only account model validation at publish is not a generated turn.
7. Register a claim under `/claim-management` with a synthetic name, your approved
   test E.164 phone, and Immediate preference. This does NOT dial. Verify reference,
   refresh persistence, form and current claim revision. For scheduled preference,
   register time/timezone, then separately schedule the call API request.
8. Policy number is staff-only in the current pinned schema. Supply/review it as
   staff. Do not expect the voice tool/customer to bypass that restriction.
9. After trunk/configuration and explicit spending authorization, restart the
   three backend services with the operator provider profile. Check readiness,
   worker probes and the telephony configuration inventory before creating a call.
10. Create exactly one call with retry disabled using the API below. Watch call
    request/attempt state in claim history and worker logs. Answer your phone.
11. Say `Hello, I am testing a synthetic vehicle collision claim.` Verify actual
    transcript, assistant reply and audible TTS. Read-only provider checks did not
    prove this step; capture exact error code/correlated IDs if it fails.

Authenticate API commands locally, retaining the token in memory only:

```powershell
$api = 'http://127.0.0.1:8000'
$credential = Get-Credential -Message 'Local acceptance account (not provider credentials)'
$login = Invoke-RestMethod -Method Post -Uri "$api/v1/auth/login" `
  -ContentType 'application/json' -Body (@{
    email = $credential.UserName
    password = $credential.GetNetworkCredential().Password
  } | ConvertTo-Json)
$projectId = $login.project_id
$headers = @{ Authorization = "Bearer $($login.access_token)" }
# Do not print $login or $headers.
```

For a dedicated NEW draft, update configuration via
`PATCH /v1/projects/{project}/agents/{agent}/versions/{draft}`:

```json
{
  "llm": {"provider_key":"groq","model":"openai/gpt-oss-20b","params":{}},
  "stt": {"provider_key":"assemblyai","model":"universal-streaming","params":{}},
  "tts": {"provider_key":"elevenlabs","voice_ref":"voice_default","params":{"model_id":"eleven_flash_v2"}},
  "tools": [{"tool_name":"propose_claim_fields","enabled":true}]
}
```

The existing `ELEVENLABS_VOICE_ID` overrides `voice_default`. Check account access
to the chosen model; change that model if needed. This body replaces draft tool
bindings, so use a dedicated draft or preserve other intentional bindings.
Publish: `POST /v1/projects/{project}/agents/{agent}/versions/{draft}/publish`.
Published versions are immutable. Get current IDs/revisions from actual responses.

Call creation (MANUAL/BILLABLE; not executed):

```powershell
$claimId = Read-Host 'Acceptance claim UUID'
$publishedVersionId = Read-Host 'Published claim-aware agent-version UUID'
$snapshot = Invoke-RestMethod -Headers $headers -Uri "$api/v1/projects/$projectId/claims/$claimId"
# Inspect response structure privately and take its current claim revision.
$currentClaimRevision = [int](Read-Host 'Current claim revision from canonical snapshot')
$callHeaders = $headers.Clone()
$callHeaders['Idempotency-Key'] = [guid]::NewGuid().ToString()
$body = @{
  agent_version_id = $publishedVersionId
  expected_claim_revision = $currentClaimRevision
  consent_reference = 'acceptance-contact-consent-20261019'
  reason = 'Explicitly authorized single synthetic acceptance call'
  retry_enabled = $false
} | ConvertTo-Json
$call = Invoke-RestMethod -Method Post -Headers $callHeaders `
  -Uri "$api/v1/projects/$projectId/claims/$claimId/calls" `
  -ContentType 'application/json' -Body $body
```

On an ambiguous response, retain the exact body/key and inspect request history;
do not generate a new key and blindly redial. Destination is the registered phone,
not an arbitrary body parameter or an LLM-supplied number. Current UI has call history
but no normal call-create/cancel/reschedule form; use actual API endpoints.

Call list: `GET .../claims/{claim}/calls`.
Detail: `GET .../claims/{claim}/calls/{request}`.
Cancel: `POST .../calls/{request}/cancel`, with `expected_request_revision`, reason
and a unique Idempotency-Key. Use actual API schema; do not terminate through SQL.

## Complete manual acceptance checklist

For every row capture timestamp, code version, claim/form revisions, redacted
request/job/session/attempt IDs, visible result, persistence after refresh and
provider correlation where applicable. Never share tokens/full links/keys.

| Step | Action / expected result | Current prerequisite or blocker |
|---|---|---|
| 1 | Register account/project, agent and claim; refresh persists reference and data | Local UI ready; not performed/seeded |
| 2 | Configure Groq/STT/TTS and claim tool; save/publish intended version | Generation/TTS model still unverified |
| 3 | Explicit call API request, actual phone rings, real SIP participant | BLOCKED: 0 outbound trunks/caller configuration |
| 4 | Speak/hear AI; short inputs and second turn both work | BLOCKED pending authorized provider/call test |
| 5 | Supply incidentDate 2026-10-01, Vehicle collision, synthetic bumper damage, Test Street, estimatedDamageAmount 1250.00, hasOtherParty false | Voice tool must make real scoped writes |
| 6 | Observe field proposals and correction in staff browser; refresh/reconnect | Verify tool receipts, SSE/canonical revisions |
| 7 | Reject invalid enum/date/money; dirty second-tab edit conflicts instead of overwriting | Local deterministic/manual case |
| 8 | Staff queues consented SMS link; real handset receives; signed callback correlates | BLOCKED: Twilio/sender/budgets/HTTPS |
| 9 | Optional separate WhatsApp link; correct compatible template and actual receipt | BLOCKED: sender/template/configuration |
| 10 | Mobile opens link, explicit exchange, one-claim access; replay/revoke denied | BLOCKED: reachable HTTPS delivery path |
| 11 | Customer completes/corrects fields; staff records operator review where required | Schema operator confirmation differs from customer attestation |
| 12 | Upload `docs/manual-acceptance/claims-20261019-sample.pdf` (1599 bytes) | File validates; real scanning BLOCKED |
| 13 | Observe pending -> clean only after actual ClamAV verdict; staff accepts evidence | No scanner; unavailable must remain explicit |
| 14 | Separate bad-format, replacement, rejection, unavailable/rescan tests | No fake clean overrides; preserve history |
| 15 | Begin/resume intake review; satisfy applicable fields/docs and staff reviews | Police report additionally required for Vehicle theft |
| 16 | Customer attests saved values, reviews current digest/revisions, confirms | Staff cannot impersonate final customer confirmation |
| 17 | Generate PDF only after current confirmation; download and visually inspect | Real renderer exists; full flow not executed here |
| 18 | Separate call: request recording consent, record explicit grant, speak recognizable phrases, end naturally | BLOCKED: egress/private shared mount |
| 19 | Playback/download actual recording as authorized staff; unrelated user denied | Must prove actual intelligible file and hash |
| 20 | Inspect runtime transcript and message provenance/completeness | Not audio retranscription; no invented timings/confidence |
| 21 | Request post-call audio transcription and compare real audio | Optional adapter implemented; BLOCKED pending real recording, upload authorization and provider policy |
| 22 | Inspect English lexical indicators on naturally completed call | >=2 user segments / >=12 words; not acoustic emotion |
| 23 | Use exact `frustrated` or `this is annoying`; include `please repeat` and `say that again` in separate segments | Verify evidence segment IDs; partial/short transcript insufficient |
| 24 | Supervisor filters correct cohorts and acknowledges/dismisses indicator; refresh audit persists | Never use indicators to adjudicate claims |
| 25 | Separate active claim/call: request takeover, eligible supervisor accepts/starts, operator answers | BLOCKED: mapped operator/trunk/configuration |
| 26 | Prove two-way human audio and AI yield; late autonomous writes blocked | Fake operator observations do not pass |
| 27 | Release/end; failed/late invite cleanup; no automatic AI resume claimed | Separate negative calls and explicit costs |
| 28 | Revoke links; cross-project/customer authorization; private evidence/PDF/recording denial | Use dedicated identities, preserve audit |
| 29 | Dedicated ended artifacts: expiry/deletion/consent withdrawal tests | Destructive tests only after separate approval |
| 30 | End all legs, cancel pending work, revoke grants, record retained data/costs | No manual database cleanup |

Use separate baseline, recording-denial/withdrawal, takeover and retention claims.
Do not finalize a claim then assume another call is allowed on that terminal claim.
Naturally complete the baseline call for complete transcript analysis; cancellation
can produce partial/insufficient evidence. Intake confirmation/PDF is not insurer
submission, adjudication or approval. Evidence/PDF deletion is not implemented by
the M8 media-delete action; no general evidence/PDF delete endpoint was found.

## Troubleshooting and evidence boundaries

* `/health` passes but `/ready` fails: inspect actual DB/revision; use launcher,
  never migrate normal dev to hide a mismatch.
* Start Voice unavailable: expected in running safe profile. Do not repeatedly
  click it or enable paid features before authorization.
* Call does not dial: inspect `telephony_not_configured`, destination approval,
  UTC window, budget, published claim tool and worker readiness. A registered
  preference is not a call request.
* Groq unavailable model: use account model inventory, not historical Llama name.
* ElevenLabs HTTP 401: endpoint permissions differ; check synthesis entitlement,
  avoid key regeneration or unauthorized paid canary.
* Field tool refuses policy number: expected staff-only schema field, not STT bug.
* Link opens phone localhost: configure separately approved customer HTTPS origin;
  no automatic tunnel was created.
* Upload remains unverified: inspect scan job/state and scanner availability;
  never mark clean manually. TXT/Markdown are not evidence upload formats.
* Final review blocked: inspect exact fields, operator review, evidence state,
  lifecycle, dirty drafts and current customer confirmation revision.
* Recording unavailable: inspect grant, feature gate, egress and real shared mount.
* Audio transcript unavailable: the batch adapter defaults disabled and requires
  both explicit upload gates, a retained consented recording and ended call. Do
  not substitute runtime messages and label them audio STT. Ambiguous submissions
  require manual reconciliation; retry never blindly creates a second paid job.
* Takeover accepted but no human: acceptance is ownership, not verified SIP join;
  require joined plus AI-yield evidence and actual bidirectional audio.
* Repeated connect/error: capture exact bounded error code, attempt/session/job ID
  and worker log timestamp, not secrets or full transcript dumps.

Database backup does not include private recording files or secret keys. Before
destructive/restore tests, pair approved DB backup, private media manifest and key
escrow. Do not run blanket integration fixtures on shared/acceptance databases.

## References and pending decisions

Repository source: `docs/insurance-claims-phase1-2.md`, `docs/insurance-claims-m3.md`,
`docs/insurance-claims-m4-m5.md`, `docs/insurance-claims-m6-m7.md`,
`docs/insurance-claims-m8-m9.md`, `docs/insurance-claims-m10.md`,
`docs/backup-restore.md`; actual claims/routes/telephony/runtime source and tests.
Older milestone docs contain historical deferred-feature notes: later source wins.

External setup references (checked without account changes):

* https://docs.livekit.io/telephony/making-calls/outbound-trunk/
* https://docs.livekit.io/telephony/making-calls/outbound-calls/
* https://docs.livekit.io/transport/self-hosting/egress/
* https://www.twilio.com/docs/messaging/guides/sending-international-sms-guide
* https://www.twilio.com/docs/whatsapp/sandbox

Next operator action: provision/approve the missing outbound trunk/caller and
destination/budget; confirm TTS/model permissions. Then explicitly authorize one
call. Messaging, public access, recording, scanner and takeover are separate gates.
No M11 implementation or production-readiness claim is included.

## Follow-up: Groq, post-call STT and recording

### Groq agent selection and compatibility

The UI creates an OpenAI draft by default. Change the DRAFT `llm.provider_key` to
`groq` and `llm.model` to `openai/gpt-oss-20b`, save, inspect and publish a new
version. The `openai/` part is a model namespace, not provider selection: the
Groq registry uses Groq's OpenAI-compatible endpoint and `GROQ_API_KEY`.

If the version has `intelligence.models.primary`, that binding takes precedence
over `llm`. Update that primary binding too (preserve other intentional policy
fields), or deliberately remove the override. Review summary/extraction/fallback
bindings separately. Merely changing an environment model variable does not
rewrite the immutable published version or an already-created session.

The existing PATCH endpoint accepts `llm` plus a full `intelligence` policy. A
minimal new draft can omit intelligence and use the `llm` binding. Do not blindly
replace an existing intelligence policy with a partial dictionary. Publish checks
account model availability separately from capability validation.

Confirmed OFFLINE: the actual Groq adapter routes GPT-OSS correctly, streams tool
argument fragments, preserves `tool_calls` and `tool_call_id` on the next request,
and accepts the claim proposal contract for deterministic server validation.
An offline malformed proposal is rejected. This is not actual LLM extraction.

Strict structured output is intentionally NOT advertised by the adapter. It does
not send `response_format`; requiring `structured_output` fails closed at strategy
validation. The provider's strict JSON-schema mode is distinct from function-call
argument validation and is documented as incompatible with streaming/tool use.
The implemented claim path uses the latter. No live generation took place.

Sources: `packages/providers/src/xymphony_providers/groq_llm.py`, provider registry,
`packages/contracts/src/xymphony_contracts/agent.py::response_llm`,
`apps/api/src/xymphony_api/model_capabilities.py`, draft/version routes and UI.
Provider documentation checked:
https://console.groq.com/docs/model/openai/gpt-oss-20b and
https://console.groq.com/docs/structured-outputs.

### Post-call adapter and safeguards

New `claims/assemblyai_transcription.py` implements
`transcribe(audio: bytes, media_type: str, content_hash: str) -> AudioTranscript`.
`execute_media` resolves it only when explicitly configured. There is no schema
change/migration. It uses existing httpx and the existing AssemblyAI key.

Required gates (default false): `CLAIM_AUDIO_STT_ENABLED`,
`CLAIM_AUDIO_STT_UPLOAD_AUTHORIZED`. The acceptance launcher's safe profile forces
both false. Optional model/deadline/poll settings are described in
[recording infrastructure](recording-infrastructure-20261019.md).

The adapter validates content hash/size/type, ended call, retained available
artifact, current recording consent and job ownership. It commits a bounded
checkpoint before upload and before billable transcript submission. Known IDs
resume polling; ambiguous POSTs fail closed. Successor jobs carry the checkpoint,
including when job creation timestamps tie. No upload URL/key/text goes into the
job checkpoint. Provider HTTP errors are bounded and sanitized.

Successful results use the existing separate `audio_transcription` segment store,
revision/hash checks and consent/deletion publication fence. Diarization A/B is
not interpreted as authoritative customer/assistant identity: speaker remains
`unknown`. Actual timestamps/confidence are retained only when supplied.

No provider audio was uploaded, and no real recording was processed. External
retention/deletion and region/model entitlement must be agreed before activation.
Local deletion does not automatically delete vendor copies. Ambiguous submissions
need manual provider reconciliation; no unsafe retry bypass was added.

### Recording infrastructure

New read-only command:

```powershell
uv run --no-sync --env-file .env python -m xymphony_api.claims.recording_check
```

Current result: credentials present, recording disabled, private root and egress
path absent. Missing local configuration produces a nonzero result. The command
does not create directories, audio, provider resources or requests. It never
claims shared storage/ACLs or live Egress are verified from setting presence.

Minimum topology, Windows/container path mapping and outstanding provisioning are
documented in [recording-infrastructure-20261019.md](recording-infrastructure-20261019.md).
No Compose service, Redis/Egress container, public port, tunnel or paid resource
was created. Existing Compose files were not changed.

### Focused validation (follow-up)

```powershell
.venv/Scripts/python.exe -B -m pytest -p no:cacheprovider tests/unit/providers/test_groq_claims_acceptance.py tests/unit/api/test_assemblyai_post_call.py tests/unit/api/test_recording_preflight.py tests/acceptance/test_post_call_persistence.py -q --tb=short
# New tests: Groq configuration/tool roundtrip, STT success/failure/retry,
# storage checks and PostgreSQL persistence/consent/uncertain submission.
# Final result: 26 passed, 1 existing Starlette/AnyIO deprecation warning.

.venv/Scripts/python.exe -B -m pytest -p no:cacheprovider tests/unit/providers/test_groq_llm.py tests/unit/providers/test_groq_claims_acceptance.py tests/unit/api/test_assemblyai_post_call.py tests/unit/api/test_recording_preflight.py tests/unit/api/test_call_recording_adapter.py tests/unit/runtime_worker tests/unit/test_acceptance_20261019.py -q --tb=short
# 144 passed (overlaps the new tests).
```

The new PostgreSQL tests use only the verified existing acceptance database, an
outer transaction and nested savepoints, then ROLLBACK. They create no database,
apply no migration, truncate nothing and retain no synthetic rows. All HTTP/SIP
responses and PCM bytes are explicit fixtures. Normal development is untouched.
Initial test-helper/import/query issues were corrected before final validation.
Additional claims/form/document/consent/handoff regression: 81 passed, 1 existing
pypdf deprecation warning. Focused Ruff checks passed; Mypy passed for all four
changed/new implementation modules; git diff --check passed. Counts overlap.

Existing safe services are not automatically restarted into a provider profile.
To load the new adapter later, restart the relevant worker with the safe launcher;
it remains disabled. Only explicit operator authorization/configuration can use
the provider profile and upload gates. M11 remains deferred.

## Browser voice reliability checkpoint — 22 October 2026

See [the reliability implementation and evidence report](voice-reliability-20261022.md)
for ownership/lifecycle fencing, cancellation/playout, browser recovery, diagnostics,
isolated PostgreSQL tests and the shared-contract handoff. Existing acceptance
claims, versions and bindings are preserved. API and both workers were restarted
under the default safe profile and passed their health checks; browser voice is
off initially. Automatic approval review blocked enabling the provider profile;
the operator subsequently enabled browser voice locally. Effective gates and
readiness were verified. The human retest produced clear audio but failed smooth
interaction: an unintentional interruption on laptop speakers, a pronunciation
complaint and a later normalized Groq-path rate limit remain. Persisted evidence
includes two committed pairs, one interrupted pair and a successful claim-tool
roundtrip. API/voice were restored to safe/off afterward and health checks pass.
Passing automated tests does not accept echo robustness, pronunciation, sustained
provider capacity or M1–M10 external functionality. M11 stays deferred.
