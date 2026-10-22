# Insurance claims: first outbound telephone acceptance — 2026-10-21

This is an operator procedure, **not evidence of a successful telephone call**.
M1–M10 acceptance is PARTIAL. M11 remains deferred. No call, SMS/WhatsApp,
generation, synthesis, microphone audio upload, recording or public tunnel was
performed during preparation. Only synthetic local application data was written.

Repository root for every PowerShell terminal below:

```powershell
Set-Location 'C:\Users\mdsai\OneDrive\Desktop\Xymphony voice\Xymphony-Voice'
```

## A — Current readiness

### Verified during this preparation

* Clean starting `main`: `40dfaffc4031f0a309263f6c81e0796e4182f877`.
  Verified origin, fetched, inspected Person 2's published commit, then
  fast-forwarded to `4d430beb0184af8c66e0e798739e1681cf0f30ed`. No new commit,
  push, conflict resolution, database migration or `.env` edit was performed.
* The integration changes 26 dashboard source/test paths and one handoff doc;
  no API/runtime/contracts/migration/infrastructure/dependency/lockfile changes.
* Docker `xymphony-postgres` is healthy, host 5433 -> container 5432.
  Acceptance database `xymphony_test_acceptance_20261019` is at
  `0037_claim_handoffs`, vector 0.8.6. Normal database `xymphony` remains at
  `0030_response_feedback`; it was not used for acceptance writes.
* Safe acceptance API, voice dispatcher, background worker and Webpack dashboard
  were started. Health/readiness and worker probes pass. Safe profile deliberately
  disables all external gates. A worker lease is not proof of voice capability.
* Real browser registration/login/logout of the documented disposable fixture identity,
  authenticated dashboard, synthetic claim registration, field save and refresh
  persistence succeeded. Actual staff login also returned 200 through HTTP.
* A committed HTTP correction emitted a real `ClaimChanged` SSE event. Browser
  retained its dirty draft and displayed the new server value/conflict. Stale
  revision returned 409; unauthenticated staff read 401; unowned project 404.
  Signed-out staff route navigation redirects to login. The customer browser,
  despite staff login, shows expired/unavailable access and recovery controls.
* Browser created/published agent `42c26413-fb60-4f4d-b01d-be50aed6190a` using
  `provider_key=groq`, model `openai/gpt-oss-20b`, and enabled
  `propose_claim_fields`. Published version appeared in call selection. No call
  request was submitted. The synthetic claim is
  `2f88062d-46b6-4ce5-83fe-d7479b9912f4`.
* Harmless committed PDF uploaded through the browser into the unconditional
  evidence requirement. Background processing persisted `scan_status=unavailable`;
  UI correctly blocks acceptance/download and final PDF generation. No scanner
  was configured or faked. A police-report upload before incident type selection
  was correctly rejected by the API; the UI now disables that case with a reason
  and enables it after a saved `Vehicle theft` value.
* Customer origin/cookie configuration is supplied by the safe launcher. Customer
  API without its own cookie returns 401 `customer_access_invalid`, not the old
  503 `customer_access_unavailable`. Staff authentication does not grant customer
  access. Positive customer/PDF flows ran in rollback tests, not a delivered link.
* Read-only provider checks: LiveKit room/trunk listing authorized (0 rooms,
  **0 outbound trunks**); Groq models GET 200 with candidate listed; AssemblyAI
  transcript-list GET 200; ElevenLabs voices GET 200 (21 voices). No generation.

### Blocking or unverified

No SIP trunk, caller ID, approved destination/country map or calling cost policy
is configured. The worker has not joined a real call room in this run. Read-only
control-plane access does not verify WebRTC media, streaming STT, generation or
TTS. No carrier account was accessed/configured. This prevents the first call.
Scanner, private recording mount/Egress and operator mapping are also absent;
they block their own later scenarios, not an unrecorded first conversation.

## B — Actual architecture

```text
Staff browser --HTTP bearer + SSE--> local dashboard/API
Dashboard customer routes --same-origin cookie/CSRF proxy--> API
API --SQL--> acceptance PostgreSQL: claim, request, job, revision, event
Background worker --SQL claim_call job--> CallOrchestrator
  -> runtime session + claim business attempt + dedicated room name
Voice worker --SQL assignment--> AgentRuntime / LiveKitMediaTransport
  --outbound WSS/WebRTC--> LiveKit room, publishes audio track, acknowledges ready
Background worker --outbound HTTPS LiveKit CreateSIPParticipant-->
  stored LiveKit outbound SIP trunk --SIP/media--> carrier --PSTN--> your phone
Phone audio -> LiveKit -> worker -> AssemblyAI streaming STT
  -> AgentRuntime -> Groq function calls -> propose_claim_fields -> PostgreSQL
  -> Groq response -> ElevenLabs TTS -> worker PCM track -> LiveKit -> phone
ClaimChanged metadata -> staff SSE -> canonical live-snapshot GET -> saved form
```

Implementation anchors:

* `apps/api/src/xymphony_api/routes/claim_calls.py`: staff call commands.
* `telephony/service.py`: authorization, version/tool checks, idempotent requests.
* `telephony/jobs.py` / `orchestration.py`: durable jobs, readiness, dispatch intent,
  reconciliation, cancellation, calling hours and reservations.
* Room is `claim-call-<attempt UUID hex>`; callee is `callee-<attempt UUID hex>`.
  Claim ID, call request ID, call attempt ID, business claim-session ID and runtime
  session ID are distinct. Do not substitute one for another.
* `apps/runtime-worker/src/xymphony_runtime_worker/main.py`: polls PostgreSQL
  assignments, joins that room, publishes its track, then acknowledges readiness.
  This is a custom worker, not a LiveKit Agents job requiring an `agent_name`.
* `packages/realtime/src/xymphony_realtime/livekit_sip.py`: actual SDK adapter.
  `sip_trunk_id` is the stored LiveKit trunk ID; `sip_number` is configured caller
  ID; `sip_call_to` is the **registered** claim contact number. Form corrections
  do not silently change the authorized dialing destination.
* `claims/runtime_adapter.py`: claim capability is bound by server persistence,
  admission receipts and worker ownership; model cannot choose a claim/session.
* `telephony/events.py` / `routes/telephony_webhooks.py`: signed webhook hints.
  Polling reconciles SIP participants independently (usually 5 seconds; uncertain
  state 30 seconds). Webhooks are not required to expose this laptop for the
  first outbound polling-based test. Signed callbacks need separately approved
  reachable HTTPS infrastructure for their own acceptance scenario.

The claim lifecycle, call state, customer confirmation and insurer submission
are separate. The application does not submit a claim to an insurer.

## C — Exact provider setup (operator only; not performed)

The existing adapter needs a **stored LiveKit SIP outbound trunk**, backed by a
compatible SIP carrier. It does not invoke Twilio Programmable Voice to dial.
Twilio Elastic SIP Trunking is one compatible choice with an official LiveKit
guide; it is recommended here as a documented path, not as proof of an existing
Twilio voice account. Telnyx/Plivo can instead supply a compatible termination
endpoint; local code still uses the resulting LiveKit trunk ID. No carrier-specific
API rewrite is needed for that path.

1. Sign in privately to [Twilio Console](https://console.twilio.com/). Review
   billing, destination-country support and number eligibility. Obtain an authorized
   voice-capable number or carrier-approved caller ID. Do not purchase automatically.
2. Open **Elastic SIP Trunking → Manage → Trunks** (the current console may group
   this under Communications). Create/select a trunk. Under **Termination**, set
   its unique `…pstn.twilio.com` hostname and authentication credential list.
   Retain the SIP username/password privately. Do not use your Twilio messaging
   API key as this SIP password.
3. Associate the permitted number with the carrier trunk. Confirm caller-ID
   ownership, trial-account restrictions, account funding and geographic dialing
   permission for the one controlled destination. Keep trunk recording disabled.
   See [Twilio trunk setup](https://www.twilio.com/docs/sip-trunking),
   [country permissions](https://www.twilio.com/docs/sip-trunking/voice-dialing-geographic-permissions)
   and [limits](https://www.twilio.com/docs/sip-trunking/scale-and-limits).
4. Open the **same** [LiveKit Cloud project](https://cloud.livekit.io/) used by
   local `LIVEKIT_URL`/API credentials. Under **Telephony → SIP trunks**, create an
   outbound trunk: carrier termination hostname, allowed caller number(s), and
   matching SIP credentials. Use the carrier's supported transport/security policy.
   If using IP restrictions, obtain current LiveKit SIP ranges from official docs;
   do not allow all addresses or guess this laptop's IP as the SIP origin.
5. Copy the resulting **LiveKit** trunk identifier into `TELEPHONY_TRUNK_ID`.
   A Twilio `TK…` trunk SID is not interchangeable with this ID. Store the approved
   E.164 caller number as `TELEPHONY_CALLER_ID`. Carrier host/password live in the
   LiveKit trunk, not invented application environment variables.
6. Read back the trunk in LiveKit and check the carrier's authenticated termination
   policy. Provisioning/listing proves configuration only. Do not use a console
   test-call button without call/spending authorization.

Outbound-only calling uses neither an inbound SIP dispatch rule nor a TwiML
application here. Carrier **origination** routes incoming phone calls; it is not
the termination setting required for this test. Buying a number alone is
insufficient. A browser microphone is not the customer's audio source for PSTN.

Sources checked 2026-10-21:

* [LiveKit Twilio setup](https://docs.livekit.io/telephony/start/providers/twilio/)
* [LiveKit outbound trunks](https://docs.livekit.io/telephony/making-calls/outbound-trunk/)
* [LiveKit outbound calls](https://docs.livekit.io/telephony/making-calls/outbound-calls/)
* [LiveKit workflow](https://docs.livekit.io/telephony/making-calls/workflow-setup/)

## D — Environment configuration

The launcher loads root `.env` into each process, pins the acceptance DB in memory,
checks actual DB identity, then starts the requested child. It never rewrites
`.env`. Running bare uvicorn from an arbitrary directory can fail to load that
file; that is not equivalent to a healthy authenticated acceptance API.

| Variables | Purpose / source / secrecy | Current state; first call; consumer |
|---|---|---|
| `DATABASE_URL`, `POSTGRES_PORT` | Local PostgreSQL; URL contains credentials | Root values present, host 5433; launcher pins acceptance name; API/workers |
| `AUTH_JWT_SECRET` | Existing staff-token signing secret | Present; required; API |
| `XYMPHONY_ENV` | Development/test/production selection | Present; use development for local cookies; API/workers |
| `CORS_ORIGINS` | Exact browser origins, nonsecret JSON list | Safe profile supplies localhost/127.0.0.1:3000; API |
| `NEXT_PUBLIC_API_BASE_URL` | Browser API URL, **public** | Launcher sets `http://localhost:8000`; dashboard build/dev startup |
| `CUSTOMER_API_BASE_URL` | Server-side customer proxy upstream | Launcher sets `http://127.0.0.1:8000`; dashboard server |
| `CUSTOMER_PUBLIC_ORIGIN`, `CUSTOMER_COOKIE_SECURE` | Customer link origin and cookie policy | Safe profile localhost:3000/false; needed for customer access, not dialing; API |
| `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | Existing LiveKit project; key/secret private | Present/read-authorized; required; API/voice/background |
| `VOICE_ENABLED`, `TELEPHONY_ENABLED` | Explicit external side-effect gates | Forced false in safe profile; manual true only after authorization; API/workers |
| `TELEPHONY_TRUNK_ID`, `TELEPHONY_CALLER_ID` | LiveKit stored trunk + approved E.164 caller | Missing; required; API/background |
| `TELEPHONY_DESTINATIONS`, `TELEPHONY_ALLOWED_COUNTRIES` | Exact E.164→ISO-country JSON map and JSON allowlist | Missing; required; API/background |
| `TELEPHONY_CALL_RESERVE_MICROUNITS`, `TELEPHONY_DAILY_BUDGET_MICROUNITS` | Positive per-call reservation and daily ceiling | Unconfigured/default 0; required; API/background |
| `TELEPHONY_CONCURRENCY` | Admission capacity | Default 1; keep 1 initially; API/background |
| `TELEPHONY_MAX_DURATION_SECONDS` | Call bound (30–1800) | Default 300; choose approved short bound; background |
| `TELEPHONY_RING_SECONDS`, `TELEPHONY_READINESS_SECONDS` | Ring/worker-ready bounds | Defaults 30/60; background |
| `TELEPHONY_CALLING_START_HOUR_UTC`, `TELEPHONY_CALLING_END_HOUR_UTC` | Allowed UTC window (start < end) | Defaults 9/17; operator must choose lawful/consented time; background |
| `TELEPHONY_MAX_ATTEMPTS`, `TELEPHONY_RETRY_DELAY_SECONDS` | Optional retry policy | Defaults 2/900; request `retry_enabled=false` for first call |
| `GROQ_API_KEY`, `ENABLED_LLM_PROVIDERS` | Existing Groq key + provider policy JSON list | Key present, candidate listed; policy default `["groq"]`; API/worker |
| `ASSEMBLYAI_API_KEY` | Streaming STT secret | Present/read-authorized; required; voice worker |
| `ELEVENLABS_API_KEY`, `ELEVENLABS_VOICE_ID` | Synthesis secret + voice fallback | Present; actual synthesis untested; voice worker |
| `MESSAGING_ENABLED`, `CLAIM_MEDIA_ENABLED`, `HANDOFF_ENABLED` | Separate message/recording/takeover gates | Safe profile false; not required for first unrecorded call |
| `CLAIM_AUDIO_STT_ENABLED`, `CLAIM_AUDIO_STT_UPLOAD_AUTHORIZED` | Separate post-call external audio upload gates | Safe profile false; leave false for first call |
| `CLAIM_SCANNER_HOST`, `CLAIM_SCANNER_PORT`, `CLAIM_SCANNER_TIMEOUT_SECONDS` | Trusted private ClamAV INSTREAM | Host missing; later document acceptance; background |
| `CLAIM_MEDIA_ROOT`, `CLAIM_MEDIA_EGRESS_ROOT` | Private shared recording storage paths | Missing; later recording scenario; API/background/Egress |

Budget units are application accounting reservations, **not a guaranteed provider
bill**. Estimate conservatively using approved tariffs and configure independent
provider spending limits. Do not invent exchange rates or treat a small integer
reservation as a monetary spending cap.

Safe presence-only checks (root; never `Get-Content .env` in a shared transcript):

```powershell
.venv/Scripts/python.exe -B -m xymphony_api.telephony.check
.venv/Scripts/python.exe -B -m xymphony_api.claims.recording_check
# Recording preflight exit 2 is expected while storage is missing.
```

Agent provider/model is persisted configuration, not a `GROQ_MODEL` environment
setting. Changing keys/policies requires restarting the API and affected worker;
changing dashboard API URLs requires restarting Next (and rebuilding production).
Changing a draft requires Save/Publish and a **new** call using that version.

## E — LiveKit/network setup

No local LiveKit/SIP/Redis/Egress Compose service is provided by this repository's
development file; PostgreSQL is its only service. Existing credentials use a
remote LiveKit project. Production Compose does not supply recording mounts.
Do not start production Compose as a shortcut: it contains a migration service.

Keep outbound HTTPS to LiveKit and AI providers, WSS and WebRTC connectivity
available. A successful room-list call proves HTTPS authorization only. During
the real test inspect worker room-join/track-ready evidence, then the correlated
SIP participant. Use LiveKit's [network reference](https://docs.livekit.io/transport/self-hosting/ports-firewall/)
for deployment-specific firewall decisions; do not indiscriminately open inbound
ports or disable Windows firewall. The cloud carrier leg originates from LiveKit,
not from a Windows-hosted SIP server.

Do not set `LIVEKIT_ROOM` to force all calls into one room. Persisted telephony
assignment chooses its dedicated room; the general worker identity is separate
from the expected SIP participant identity. Do not manually join random rooms or
use an unrelated browser Playground session to validate a claims call.

Signed LiveKit callback endpoint exists at `POST /v1/webhooks/livekit`. It records
correlated hints and schedules reconciliation. No public callback URL variable is
required for polling-based outbound dialing. Later callback acceptance requires
an approved HTTPS API deployment reachable from LiveKit, registered in that
project's webhook configuration. Do not expose localhost or use an unapproved
tunnel. Messaging callbacks have a separate mandatory URL/policy; see section K.

## F — Groq / STT / TTS checklist

1. Agent Overview → LLM provider **Groq**, model **openai/gpt-oss-20b**.
   `openai/` in the model ID does not select the OpenAI adapter.
2. If `intelligence.models.primary` exists, it overrides `llm`; the integrated
   Overview updates both while retaining unrelated intelligence policy/tools.
   Audit summary/extraction/fallback bindings separately; do not leave accidental
   OpenAI overrides enabled. For the initial minimal agent, no override is needed.
3. Enable built-in `propose_claim_fields`, Save draft, Publish draft. Confirm v1
   is immutable/published and the call selector names the Groq model. Publishing
   performs a read-only model availability check, not content generation.
4. STT provider `assemblyai`, model `universal-streaming`, conversation language
   `en` for this initial test. TTS `elevenlabs`; `voice_default` resolves through
   `ELEVENLABS_VOICE_ID`. An explicit version voice reference takes precedence
   during synthesis. Confirm that voice/key/model entitlement privately.
5. Use short intake instructions: ask one fact at a time; propose only facts the
   caller supplied; never assert coverage, approval or insurer submission.

The streaming adapter supports function calls; tool results retain tool-call IDs
and deterministic domain validation. It does **not** send strict `response_format`.
An explicit strict structured-output requirement is rejected rather than silently
ignored. Groq documents that structured outputs and streaming/tools have distinct
constraints: [model](https://console.groq.com/docs/model/openai/gpt-oss-20b),
[tool use](https://console.groq.com/docs/tool-use/overview),
[structured outputs](https://console.groq.com/docs/structured-outputs).
Offline tests cover streamed arguments, tool results and persistence. Actual
generation remains unverified until authorized live use.

STT transcript listing and TTS voice listing do not prove real recognition or
synthesis. Confirm them during the call, including short utterances, multiple
turns and interruption. Do not upload a call recording just to check a key.
Provider references: [AssemblyAI streaming](https://www.assemblyai.com/docs/streaming/migration-guides/dg_to_aai_streaming)
and [ElevenLabs streaming](https://elevenlabs.io/docs/eleven-api/guides/how-to/best-practices/latency-optimization).
These explain provider capabilities; do not silently replace the repository's
persisted STT/model binding with a newly advertised model during acceptance.

## G — Pre-call checklist

- [ ] Operator has approved the controlled destination, contact consent, tariff,
      caller ID, cost ceiling and calling window. No unattended dialing/retry.
- [ ] Docker Desktop Linux engine healthy; existing pgvector container on 5433.
- [ ] Acceptance launcher `check` reports the designated name and revision 0037.
- [ ] API health/ready, dashboard, both worker probes pass (section L).
- [ ] Correct API origin; staff login works; another project's data is denied.
- [ ] Synthetic claim uses your **real controlled** destination as registered
      contact. Do not dial the reserved fictional number in preparation records.
- [ ] Groq candidate version published, claims tool enabled; correct STT/TTS.
- [ ] LiveKit stored outbound trunk is present and matches carrier credentials.
- [ ] Caller is authorized; destination country/trial restrictions permit it.
- [ ] Root `.env` is preserved; process-only policy is consistent in API/workers.
- [ ] No unexpected queued/running jobs or voice requests. Launcher refuses worker
      startup when they exist; inspect them, never delete rows to bypass it.
- [ ] Phone has signal/audio; network permits worker media. No browser mic required.
- [ ] Logs open; no recording/message/upload/takeover gates enabled incidentally.

## H — Exact first-call procedure (manual, potentially billable)

**Do not execute this section until the operator authorizes live provider usage.**
Preparation left the stack safe, not enabled for calling.

1. Complete carrier/LiveKit steps C and checklist G. Stop only your safe API and
   two worker terminals with Ctrl+C; keep PostgreSQL/dashboard running. Wait for
   graceful worker drain. Do not stop unrelated services.
2. Open three PowerShell terminals at repository root. In **each**, set the same
   operator-approved process configuration. Existing provider secrets load from
   root `.env`; do not paste them into commands/reports. Example policy entry:

   ```powershell
   $env:TELEPHONY_TRUNK_ID = Read-Host 'LiveKit outbound trunk ID (not carrier SID)'
   $env:TELEPHONY_CALLER_ID = Read-Host 'Authorized E.164 caller number'
   $testDestination = Read-Host 'E.164 destination you control and authorize'
   $destinationCountry = Read-Host 'Verified two-letter ISO country'
   $env:TELEPHONY_DESTINATIONS = (@{ $testDestination = $destinationCountry } | ConvertTo-Json -Compress)
   $env:TELEPHONY_ALLOWED_COUNTRIES = ConvertTo-Json -InputObject @($destinationCountry) -Compress
   $env:TELEPHONY_CALL_RESERVE_MICROUNITS = Read-Host 'Approved conservative per-call reservation units'
   $env:TELEPHONY_DAILY_BUDGET_MICROUNITS = Read-Host 'Approved daily reservation ceiling units'
   $env:TELEPHONY_CALLING_START_HOUR_UTC = Read-Host 'Approved UTC start hour (0-23)'
   $env:TELEPHONY_CALLING_END_HOUR_UTC = Read-Host 'Approved UTC end hour (1-24, greater than start)'
   $env:TELEPHONY_CONCURRENCY = '1'
   $env:TELEPHONY_MAX_DURATION_SECONDS = '120'
   $env:TELEPHONY_RING_SECONDS = '30'
   $env:TELEPHONY_READINESS_SECONDS = '60'
   $env:ENABLED_LLM_PROVIDERS = '["groq"]'
   $env:CORS_ORIGINS = '["http://localhost:3000","http://127.0.0.1:3000"]'
   $env:CUSTOMER_PUBLIC_ORIGIN = 'http://localhost:3000'
   $env:CUSTOMER_COOKIE_SECURE = 'false'
   $env:MESSAGING_ENABLED = 'false'
   $env:CLAIM_MEDIA_ENABLED = 'false'
   $env:CLAIM_AUDIO_STT_ENABLED = 'false'
   $env:CLAIM_AUDIO_STT_UPLOAD_AUTHORIZED = 'false'
   $env:HANDOFF_ENABLED = 'false'
   # Set these two ONLY after live usage authorization:
   $env:VOICE_ENABLED = 'true'
   $env:TELEPHONY_ENABLED = 'true'
   ```

   The 120-second example is a duration bound, not a dollar cap. Review all values.
   Do not enable automatic retries. `--provider-config` retains process policy;
   omitting it deliberately forces the external gates false again.
3. Start API, voice and background in their respective terminals:

   ```powershell
   # API terminal
   .venv/Scripts/python.exe -B scripts/acceptance-20261019.py api --provider-config
   # VOICE terminal
   .venv/Scripts/python.exe -B scripts/acceptance-20261019.py voice --provider-config
   # BACKGROUND terminal
   .venv/Scripts/python.exe -B scripts/acceptance-20261019.py background --provider-config
   ```

4. Verify health and worker probes in L. Open `http://localhost:3000/login`.
   Use your acceptance-only staff identity, or Create an account in this isolated
   API. No production account is required. The documented disposable fixture
   identity used during preparation exists here; credentials are deliberately not
   repeated in this runbook. You may register your own synthetic acceptance account
   instead. Registration selects its returned project; workspace switching remains
   unavailable. Do not manually enter another project's ID.
5. Agents → Create agent → name `Claims First Phone Test`, English → Create.
   Overview: Groq/model/tool/STT/TTS as F; Save draft then Publish draft. Reuse the
   preparation agent only if you are in that same acceptance project and verify
   its published version. Do not change production agent versions.
6. Claims → Register a claim. Use a synthetic name and **your authorized real
   E.164 phone number**. Immediate preference records intake only; it does not dial.
   Scheduled preference also does not itself schedule a call request.
7. In the new claim's **Call requests** panel select the agent and published
   version. Select **As soon as eligible** (still subject to calling hours/budget),
   enter a non-sensitive consent reference matching `[A-Za-z0-9_.:-]+` and reason,
   and check the authorization checkbox. Confirm the registered number is the
   exact allowlisted destination. Future local time uses the browser's IANA timezone
   and sends an aware UTC instant; avoid ambiguous DST times for the first test.
8. **You**, not Codex, click **Request authorized call** once. This is the point
   that authorizes dialing. Do not also submit a duplicate API request.
9. Expect a persisted request ID/state, then preparing → ready → initiating /
   dialing → connected. The worker must join/publish before SIP dispatch. Watch
   Call history (15-second refresh) and Refresh requests. A queued/ready request
   is not evidence of ringing; `uncertain` means reconcile, never blindly redial.
10. Answer your phone. Confirm the greeting is audible and intelligible. Say a
    distinctive synthetic phrase, then supply e.g. incident location “Synthetic
    Orchard Road” and incident type “Vehicle theft”. Keep turns short and verify
    both directions. The staff browser does not need microphone permission.
11. Verify runtime transcript contains your actual words and an assistant response.
    Verify `propose_claim_fields` execution and canonical saved field value/status;
    a plausible spoken answer alone does not prove extraction. Observe the staff
    form update through SSE, then refresh and confirm persistence. Proposals may
    be `awaiting_confirmation`; they must not become operator/customer confirmations.
12. Correct one saved value in another staff tab while holding a dirty edit. Verify
    conflict UI preserves the draft and requires explicit resolution; do not claim
    stale data saved. Optional RAG/tools require attached/published knowledge and
    concrete retrieved/tool-result evidence, not a model guess.
13. End by hanging up, or use **Cancel call request** once and wait for lifecycle
    reconciliation. The application deletes its dedicated room on termination;
    status may briefly remain ending/cancellation requested. Verify no participant
    remains and no automatic retry occurred. Do not delete database rows.
14. Refresh history and inspect request/attempt IDs, connected/ended timestamps,
    duration, runtime transcript and persisted claim. Preserve sanitized evidence.
    Recording unavailable is expected in this initial profile. Do not enable it
    retroactively or infer a recording from runtime text.
15. Return to the safe profile when finished: stop these three processes, remove
    the process-only live gate settings or close their terminals, and restart
    without `--provider-config`. Do not reset the database or alter root `.env`.

### Actual API alternative (use instead of UI, never both)

Only after the same authorization and prerequisites, with `$headers` containing
your staff bearer token in memory and the correct selected project/claim IDs:

```powershell
$base = "http://127.0.0.1:8000/v1/projects/$projectId/claims/$claimId"
$snapshot = Invoke-RestMethod "$base/live-snapshot" -Headers $headers
$requestBody = @{
  agent_version_id = $publishedVersionId
  expected_claim_revision = $snapshot.claim.revision
  consent_reference = 'manual-phone-acceptance-20261021'
  reason = 'Authorized synthetic first telephone test'
  retry_enabled = $false
} | ConvertTo-Json -Compress
$operationHeaders = $headers.Clone()
$operationHeaders['Idempotency-Key'] = [guid]::NewGuid().ToString('N')
$call = Invoke-RestMethod "$base/calls" -Method Post -Headers $operationHeaders -ContentType 'application/json' -Body $requestBody
# Do not echo the bearer header/token. Keep body/key unchanged for ambiguous retry.
$status = Invoke-RestMethod "$base/calls/$($call.call_request_id)" -Headers $headers
$status | Select-Object call_request_id,state,revision,attempt_count,failure_code
```

Cancellation is `POST $base/calls/{requestId}/cancel` with a new idempotency key
and `{expected_revision:<latest request revision>, reason:"Operator cancellation"}`.
Reschedule is `POST .../reschedule` with those fields plus `scheduled_at` (aware
ISO timestamp) and `timezone` (IANA); only eligible undialed requests permit it.
Do not use an invented `expected_request_revision` field.

## I — Troubleshooting

Define these safe diagnostics in your operator shell. `$headers` is populated
privately after normal login; never print it. Read-only API calls may maintain
bounded admission/stream metadata in the acceptance database.

```powershell
# D1: local liveness and real DB readiness
Invoke-RestMethod http://127.0.0.1:8000/v1/health
Invoke-RestMethod http://127.0.0.1:8000/v1/ready
# D2: worker leases
.venv/Scripts/python.exe -B scripts/acceptance-20261019.py health-voice
.venv/Scripts/python.exe -B scripts/acceptance-20261019.py health-background
# D3: local telephony presence (does not call/list a carrier)
.venv/Scripts/python.exe -B -m xymphony_api.telephony.check
# D4: exact persisted request, history and canonical fields
Invoke-RestMethod "$base/calls/$requestId" -Headers $headers | Select-Object state,revision,attempt_count,failure_code
Invoke-RestMethod "$base/call-history" -Headers $headers
Invoke-RestMethod "$base/live-snapshot" -Headers $headers
# D5: recording path preflight
.venv/Scripts/python.exe -B -m xymphony_api.claims.recording_check
# D6: container status/logs
docker compose ps postgres
docker compose logs --tail 80 postgres
# D7: application log capture, if launched with section L's Tee-Object commands
Get-Content .\claims-api-20261021.log -Tail 80 -Wait
Get-Content .\claims-voice-20261021.log -Tail 80 -Wait
Get-Content .\claims-background-20261021.log -Tail 80 -Wait
```

Do not share raw logs/history/claim snapshots containing private facts or tokens.
The phone number itself is not necessary in a shared error report. The following
matrix identifies the service/layer to inspect; use D1–D7 commands above exactly.

| Symptom | Layer / diagnostic | Healthy evidence / next correction |
|---|---|---|
| Missing trunk / `telephony_not_configured` | D3, LiveKit project's outbound trunk list | Stored trunk in same project + all required positive policy values; provision C |
| Staff auth 503 | API terminal, D1; check `AUTH_JWT_SECRET` presence without value | Root launcher loads key; restart API from root, do not bypass auth |
| Staff 401/403/404 | D4, correct login/project/role | Real staff token/project membership; 404 can intentionally hide unowned claim |
| Forbidden destination | `call_destination_denied`, D3 | Exact registered E.164 and ISO allowlist; correct operator map, not form contact |
| Carrier geographic restriction | background D7 + carrier trunk logs/geographic permissions | Carrier permits actual number range; operator approves only needed country |
| Invalid caller ID | D3 + carrier call logs | Caller owned/approved for trunk, E.164; correct caller setting |
| SIP authentication rejection | Background D7, LiveKit trunk + carrier termination logs | Matching SIP credential list, hostname and approved source policy |
| No ringing | D4, D2, then LiveKit participant/carrier logs | Worker-ready then dispatched SIP leg; distinguish no intent from carrier rejected INVITE |
| `call_worker_not_ready` | Voice D7, D2; LiveKit room/track | Assignment owner joins same room and publishes before timeout; inspect bootstrap/provider config |
| Agent fails to join | Voice D7 + outbound WSS/media network | Correct LiveKit key/project and room; fix connectivity without disabling firewall |
| Connected but silent | D4 plus voice D7 | Correlated SIP participant active; greeting/TTS track actually published; inspect STT/LLM/TTS separately |
| One-way audio | LiveKit media metrics, worker and carrier logs | Incoming PCM reaches STT; outbound PCM heard on phone; check carrier codec/media/NAT path |
| Agent joined, does not speak | Voice D7; transcript and provider error codes | Connected greeting receipt and TTS frames; joining a room alone is insufficient |
| Groq/model error | Voice D7, persisted version via API | Effective provider/model correct and model listed; no strict-output mismatch, account entitlement/rate limit |
| STT fails | Voice D7, AssemblyAI console/account | Real final transcript for actual audio; check key permissions/concurrency/model/language |
| TTS fails | Voice D7, ElevenLabs voice/account | Actual PCM output and audible reply; verify voice/key synthesis entitlement |
| Claim tool fails | Runtime/tool receipts, D4 | Correct server-bound claim/attempt, admitted turn and enabled tool; validation failure is not saved success |
| Claim value not persisted | D4, API/voice logs | Canonical field revision/value changes; distinguish proposal rejection, conflicts and absent tool execution |
| SSE not updating | Browser Network `/events` + `/live-snapshot`, D4 | `ClaimChanged` metadata triggers canonical refetch; inspect bearer/cookie expiry, cursor/resync and browser origin |
| UI operation hangs | Browser Network, API D7 | Ordinary claims requests time out after 30 seconds and release guards; result may be unknown, retain receipt |
| Unexpected disconnect | D4 and both worker logs | End state supported by timestamps/participant observation; inspect duration limit, worker fencing and network |
| State `uncertain` | D4, carrier/LiveKit evidence, background D7 | Reconciliation resolves intent; never create a second call to hide ambiguity |
| Recording unavailable | D5, background D7, Egress/shared mount | Explicit consent + private shared artifact; missing mount is a prerequisite, not mockable success |
| Evidence unavailable | Background D7 + configured private ClamAV | Actual scan `clean` required; do not mark clean manually or fake a scanner |
| Customer API 503 | API launch environment, D1 | Local origin/secure-cookie policy consistent; use safe launcher for localhost |

Original exception details for jobs are persisted as sanitized ledger error data;
inspect the scoped jobs API/OpenAPI and job kind/code rather than logging raw
provider payloads. Never retry a potentially dispatched call with a new key just
because the console printed a generic warning.

## J — Post-call verification

1. GET request and call history: correlate all identifiers; inspect terminal state,
   failure code and connected/ended evidence. Missing timing is unavailable, not 0.
2. GET live snapshot and refresh browser: verify extracted value, field/form/claim
   revisions and expected awaiting-confirmation status; conversation text alone
   does not prove a claim mutation.
3. Call history → attempt → runtime transcript. It is persisted runtime text,
   not an audio-derived transcript. Compare with phrases actually spoken.
4. Supervisor view is owner/admin only. An empty queue or monitoring UI is not
   proof of a successful human SIP leg. Human joined + AI yielded is distinct from
   accepted/invited. Return to AI is currently unavailable after yield.
5. Recording and post-call STT remain disabled for the first call. The filesystem
   Egress adapter needs the same private bytes visible to Egress/API/background;
   LiveKit Cloud alone does not give this Windows host that filesystem. No private
   object-store download adapter is implemented here.
6. Later batch STT requires retained granted-consent audio AND both upload gates.
   The current AssemblyAI batch adapter uses the US endpoint and checkpoints a
   known submission ID for retry; ambiguous submission must be reconciled manually,
   not blindly reuploaded. Local deletion does not delete provider-side artifacts.
7. M9 indicators are English transcript lexical cues; no acoustic emotion/fraud/
   credibility/coverage inference is accepted. Preserve that limitation in reports.

See [recording infrastructure](recording-infrastructure-20261019.md) for the full
private-mount/ACL/consent/retention requirements; none was provisioned here.

## K — Remaining acceptance campaign

Run independently after the first call; record actual evidence, errors and costs.

1. Real-time updates: two browsers, save/proposal races, stale revisions, SSE
   reconnect/resync, refresh persistence and cross-project/role denial.
2. SMS (paid/operator action): Twilio sender and destination registration; existing
   `TWILIO_ACCOUNT_SID`, `TWILIO_API_KEY_SID`, `TWILIO_API_KEY_SECRET`,
   `TWILIO_AUTH_TOKEN`, `TWILIO_SMS_SENDER`; encrypted outbox `MESSAGING_KEYS` /
   `MESSAGING_KEY_ID`, destination/country/channel budgets and cooldown policy.
   `MESSAGING_CALLBACK_URL` must be approved external HTTPS
   `/v1/webhooks/messaging/twilio`, without an existing query. Enable
   `MESSAGING_ENABLED` only after authorization; prove receipt, not merely accepted.
3. WhatsApp separately: approved `TWILIO_WHATSAPP_SENDER` and
   `TWILIO_WHATSAPP_CONTENT_SID`; adapter template variable `1` is the secure URL.
   Do not assume an arbitrary sandbox template can carry the claim link.
4. Customer links: reachable approved `CUSTOMER_PUBLIC_ORIGIN`, secure cookies and
   exact CORS/proxy; delivered `/claims/access#token=…`, one-use exchange, expiry,
   rotation/revoke, CSRF/context, same-claim-only resumption. A remote phone cannot
   open this computer's localhost URL. No customer-wide list/self-registration
   contract exists; customer access is one linked claim, not staff membership.
5. Evidence: synthetic committed sample, conditional requirement selection,
   invalid/oversized files, private ClamAV, clean versus accepted decisions,
   replacement/rejection, stale review and authorization. Never fake clean.
6. Review/confirmation/PDF: complete required saved fields/operator reviews and
   documents, resume lifecycle if registered, customer attests current digest,
   queue immutable PDF, download actual bytes, inspect pages/fonts and verify
   old exports become historical. Staff completion is not customer confirmation
   or insurer submission. Printing a draft is not a generated confirmed PDF.
7. Recording: separately provision consented Egress/private shared storage and
   review ACLs, retention/delete/recovery. Do not expose an audio directory.
8. Post-call STT (external upload): explicit policy/data-residency/provider-retention
   authorization, then both `CLAIM_AUDIO_STT_ENABLED` and
   `CLAIM_AUDIO_STT_UPLOAD_AUTHORIZED`; verify actual recorded phrases, segment
   provenance, retry checkpoints and persistence. Do not enable during preparation.
9. Supervisor/human takeover (another billable SIP leg): approved
   `HANDOFF_OPERATORS` staff-UUID→E.164 map, allowed policy/budget, `HANDOFF_ENABLED`;
   verify exclusive owner, real human join, AI yield, cancellation/cleanup and
   honest release state. No automatic return-to-AI acceptance is claimed.

## L — Startup, access, logging and shutdown

Prerequisites: existing Docker Desktop (Linux engine), repository `.venv`, Node/npm
and installed dashboard dependencies. No installation was performed. Use the
existing pgvector volume; never `down -v`. Do not touch native PostgreSQL on 5432.
OneDrive can lock build files; keep only one Next dev server and wait for any build
to finish before restarting it. Do not delete unrelated files/caches to mask errors.

### Safe startup order (no provider configuration required)

Reuse existing processes. Check ports first. Every long-running command gets its
own PowerShell terminal and remains open. The optional Tee capture files below
are ignored `*.log`; they may contain private metadata and must not be committed.

```powershell
# Terminal 0: start Docker Desktop manually if not already running.
docker info --format '{{.ServerVersion}}'
docker compose ps postgres
# Only if the existing compose service is stopped; root .env supplies POSTGRES_PORT:
docker compose up -d postgres
docker port xymphony-postgres 5432/tcp
docker exec xymphony-postgres pg_isready -U xymphony -d xymphony_test_acceptance_20261019
Test-NetConnection 127.0.0.1 -Port 5433 -InformationLevel Quiet
.venv/Scripts/python.exe -B scripts/acceptance-20261019.py check
# Do NOT run migrate: the acceptance DB is already at the expected head.

# Terminal 1: safe API
.venv/Scripts/python.exe -B scripts/acceptance-20261019.py api 2>&1 | Tee-Object -FilePath .\claims-api-20261021.log
# Terminal 2: safe voice dispatcher (not a real voice session)
.venv/Scripts/python.exe -B scripts/acceptance-20261019.py voice 2>&1 | Tee-Object -FilePath .\claims-voice-20261021.log
# Terminal 3: safe background worker
.venv/Scripts/python.exe -B scripts/acceptance-20261019.py background 2>&1 | Tee-Object -FilePath .\claims-background-20261021.log
# Terminal 4: integrated Webpack dashboard
.venv/Scripts/python.exe -B scripts/acceptance-20261019.py dashboard 2>&1 | Tee-Object -FilePath .\claims-dashboard-20261021.log
```

This run used the same launcher commands without Tee in persistent Codex terminal
sessions; their logs are in those terminal outputs, not pre-existing `.log` files.
Do not start the commands above as duplicates just to create logs. On an operator
restart use Tee, then `Get-Content <matching file> -Tail 80 -Wait`. For the current
Codex sessions ask to read the API/voice/background/dashboard terminal output.

The dashboard launcher runs from `apps/dashboard`:
`npm run dev -- --webpack --hostname 127.0.0.1 --port 3000`, with
`NEXT_PUBLIC_API_BASE_URL=http://localhost:8000` and
`CUSTOMER_API_BASE_URL=http://127.0.0.1:8000`. The API runs from repository root:
`.venv/Scripts/python.exe -B -m uvicorn xymphony_api.main:create_app --factory --host 127.0.0.1 --port 8000`,
but use the launcher so the database/gates are pinned correctly.

The staff client reads `NEXT_PUBLIC_API_BASE_URL` (fallback localhost:8000);
the server customer proxy reads `CUSTOMER_API_BASE_URL`, then public variable,
then localhost:8000. Never put provider keys in `NEXT_PUBLIC_*`. Use localhost
consistently in the browser so cookie/origin checks match. The generic Next page
title is not proof of the application identity; verify actual claims routes/API.

### Verification/access

```powershell
Invoke-RestMethod http://127.0.0.1:8000/v1/health
Invoke-RestMethod http://127.0.0.1:8000/v1/ready
.venv/Scripts/python.exe -B scripts/acceptance-20261019.py health-voice
$LASTEXITCODE # expect 0
.venv/Scripts/python.exe -B scripts/acceptance-20261019.py health-background
$LASTEXITCODE # expect 0
(Invoke-WebRequest http://localhost:3000/login -UseBasicParsing).StatusCode
Get-NetTCPConnection -State Listen | Where-Object LocalPort -In 3000,8000,5433 | Select-Object LocalAddress,LocalPort,OwningProcess
```

URLs: dashboard `http://localhost:3000/`, staff login `/login`, staff claims
`/claim-management`, supervision `/claim-supervision`, customer `/claims/access`
and `/claims/current`, OpenAPI `http://127.0.0.1:8000/docs` and `/openapi.json`.
Loopback application listeners are not public. Existing Docker PostgreSQL publishes
5433 on the host as originally configured; its mapping was not altered.

### Stop safely

Use **Ctrl+C in each identified service terminal**, allowing worker drain before
API shutdown. Stop the background worker, voice worker, API and dashboard when
no call is active. `Get-Content -Wait` is a separate log reader; Ctrl+C stops that
reader only. Do not kill every Python/Node process or terminate Docker Desktop.
For Codex-started services ask to stop those four specific sessions. If a terminal
is lost, identify the exact launcher PID/role first; never use a stale PID copied
from historical docs. Recheck listeners and worker leases after stopping.

PostgreSQL was already running; leave it running. If the operator deliberately
needs to stop only this Compose dependency after all consumers stop:
`docker compose stop postgres` preserves its volume. Never remove/recreate it.

## Preparation validation record

Commands run from repository root unless noted. Counts overlap; do not add runs
as unique coverage. All network generation/audio/call transports were mocked in
tests. Rollback acceptance tests positively verify the existing dedicated DB and
do not create/drop/migrate it.

* `.venv/Scripts/python.exe -B -m pytest -p no:cacheprovider tests/unit tests/acceptance -q --tb=short`
  — **980 passed**, 12 dependency/deprecation warnings. Includes auth/lifecycle,
  customer isolation, runtime/tool persistence, revisions, PDF/evidence, recording,
  post-call STT, SIP and handoff cases. Real scanner/carrier/media are not accepted.
* `.venv/Scripts/python.exe -B -m mypy` — **232 source files passed**.
* Scoped Ruff on claims/telephony/runtime-worker/acceptance launcher — passed.
* Dashboard Node helper tests — **51 passed** on integration, then **53 passed**
  after timeout regressions; final run **54 passed / 0 failed**, including the
  conditional-upload regression. The timeout test was first run against the old
  source and failed because no request deadline/abort signal existed.
* Dashboard `npm exec tsc -- --noEmit --incremental false` passed after final fixes.
  `npm run lint` passed with zero errors and the existing warning in
  `agents/[id]/voice/page.tsx:110`.
* `npm run build -- --webpack` passed on integration and the timeout fix. The final
  repository build then failed at generated `.next/server/app/insurance-claims`
  with Windows `EPERM unlink`, before compilation. No source defect was reported.
  To finish validation without deleting locked output, copied the dashboard to
  `C:\Users\mdsai\AppData\Local\Temp\xymphony-claims-build-gl4axups\dashboard`,
  excluding node_modules, .next, env/log files and TypeScript caches. All **80**
  copied source/config/public/package files were hash-compared with the checkout.
  A directory junction reused existing node_modules; no installation or config
  change. The exact final source passed the complete production Webpack build,
  TypeScript and page generation there. This establishes a source build, not
  resolution of the OneDrive/generated-output filesystem limitation in place.
  Temporary build output remains outside the repository; no cleanup was needed.
* Actual browser/API checks and provider read-only checks are listed in A.

Final checks: `git diff --check` passed; secret-value scan against the configured
root secret values found no matches in changed source/runbook; `.env` byte hash
remained identical. Final DB inventory is one synthetic user, one claim, one
1,599-byte evidence document, one completed scan job, zero queued/running jobs
and **zero call requests**. No real customer record was used.

No new backend/API contracts, schema, dependencies or `.env` changes were needed.
The two presentation/recovery fixes remain uncommitted for review. Publication of
the older checkpoint does not establish acceptance of any external scenario.
