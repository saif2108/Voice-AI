# Insurance claims through browser voice — 2026-10-22

## Decision

**PSTN is not required for the claims conversation path.** Existing Playground
voice, claim-session association, worker bootstrap, claim tools and persistence
can be composed without Twilio, Plivo, a phone number purchase or a SIP trunk.
No production application adapter or database migration was necessary.

This is not a zero-cost or live-voice acceptance claim. Remaining free quotas for
the actual accounts have not been established. No microphone permission, media
connection, real STT/LLM/TTS, external audio upload or phone call was initiated.
The current API deliberately rejects voice startup. Stop before Start voice until
the account owner confirms the quota and data-processing requirements below.

## What exists and the exact path

```text
staff login / published version / Playground session (channel=playground)
  + POST claim/sessions {runtime_session_id, expected_claim_revision}
  -> staff-authorized claim business attempt bound to that runtime session

explicit Start voice click
  -> POST project/sessions/{runtimeId}/voice-token (VOICE_ENABLED gate)
  -> server-assigned xymphony-session-{id}-{suffix} room + scoped participant JWT
  -> browser LiveKit connection + explicit microphone permission/publishing
  -> PostgreSQL polling voice dispatcher + fenced worker joins same room
  -> actual microphone PCM -> AssemblyAI streaming STT -> AgentRuntime
  -> Groq -> propose_claim_fields -> existing claim service + PostgreSQL
  -> Groq response -> ElevenLabs PCM -> LiveKit worker track -> browser speakers
  -> ClaimChanged metadata SSE -> staff canonical snapshot GET -> dashboard
```

There is **no** call request/job, SIP participant or telephone-room readiness
handshake in this path. A claim business session is not a telephone call. Its
`claim_session_id` differs from the Playground's `runtime_session_id` and claim ID.

Source anchors:

| Stage | Actual implementation |
|---|---|
| Browser mode/session/version/history | `apps/dashboard/app/agents/[id]/playground/page.tsx` |
| Microphone, states, audio attachment, stop/error handling | `apps/dashboard/app/components/voice-session.tsx` |
| Participant token/authentication/gate | `apps/api/src/xymphony_api/routes/sessions.py::start_session_voice` |
| Browser room naming, pause/resume/complete | `apps/api/src/xymphony_api/services.py::SessionService` |
| Claim binding/revisions | `routes/claims.py`, `claims/service.py::create_attempt` |
| Dispatcher/ownership/media | `apps/runtime-worker/src/xymphony_runtime_worker/main.py` |
| Bound tool/context installation | `xymphony_runtime_worker/bootstrap.py`, `claims/runtime_adapter.py::bound_adapter` |
| Actual media transport | `packages/realtime/src/xymphony_realtime/livekit_transport.py` |
| STT/LLM/TTS | `packages/providers/src/xymphony_providers/{assemblyai_stt,groq_llm,elevenlabs_tts}.py` |
| Claim dashboard invalidation | `claims/events.py`, `claims/streams.py`, dashboard `claim-form.tsx` |

The worker only demands a correlated SIP participant when the runtime channel is
`telephony`. Browser `playground` uses the existing media transport directly.
Claim tools require the persisted association, published enabled tool binding,
admitted turn, current staff authority and actual worker ownership fence. Claims
are not patched directly by the browser to simulate model extraction.

## Cost and authorization boundary — unresolved

| Operation | Classification | Allowed during this preparation? |
|---|---|---|
| Source inspection, offline doubles, rollback tests | Local | Yes; executed |
| API health/login/local claim/session metadata | Local, no provider request | Read-only checks executed; synthetic writes only inside rollback tests |
| Public pricing documentation | Read-only web research | Executed |
| Voice token for a real session | Local JWT signing, but assigns room and schedules worker/provider work | Not executed |
| LiveKit connection / active media | May consume hosted transport quota | Not executed |
| AssemblyAI streaming | Sends live audio externally; uses transcription quota | Not executed |
| Groq generation/function calls | Token quota; may be billable on a paid plan | Not executed |
| ElevenLabs synthesis | Consumes account credits | Not executed |
| PSTN, messages, recordings/batch audio STT | Separate external actions | Disabled; not tested |

The account owner must privately verify the **actual account/project** plan,
remaining balance, model/voice entitlement, limits and overage behavior in:

* [LiveKit Cloud](https://cloud.livekit.io/): project usage/billing and WebRTC/data
  allowance. This custom worker uses external providers directly; LiveKit inference
  credits do not automatically cover those accounts.
* [AssemblyAI dashboard](https://www.assemblyai.com/dashboard): remaining trial/free
  transcription balance and streaming availability/concurrency for the configured
  key/model. Confirm live synthetic microphone audio may be processed externally.
* [Groq Console](https://console.groq.com/): actual Free versus Developer plan,
  `openai/gpt-oss-20b` access and remaining rate limits; a model-list response is
  not proof of remaining free generation allowance.
* [ElevenLabs](https://elevenlabs.io/): remaining credits, configured voice and
  synthesis/model/API entitlement. Public free-plan availability does not prove
  that this existing account has unused credits or cannot incur overage.

Official information checked 2026-10-22: [LiveKit pricing](https://livekit.com/pricing),
[AssemblyAI free streaming](https://support.assemblyai.com/articles/6624858530-is-streaming-stt-included-with-the-free-tier),
[AssemblyAI trial](https://support.assemblyai.com/articles/5370767329-can-i-sign-up-for-free),
[Groq billing](https://console.groq.com/docs/billing-faqs),
[ElevenLabs API credits](https://elevenlabs.io/docs/help-center/technical/how-much-does-it-cost-to-use-the-api).
These describe available plans, not this user's entitlement. No account was
upgraded, no payment method added, and no provider-account API operation performed.

**Do not infer consent from microphone permission alone.** This is a staff-driven
synthetic acceptance exercise. Obtain explicit authorization for external audio
processing and its acceptable cost before enabling the voice feature. Browser
attempt binding has no `consent_reference` field; do not invent one or claim that
it records telephone contact/recording consent. Real customer consent/auditable
browser consent collection is outside what this existing staff test proves.

## Current services and data safety

Verified during this run:

* Existing dashboard: `http://localhost:3000/login`, HTTP 200.
* Existing API: `http://127.0.0.1:8000/v1/health` and `/v1/ready`, HTTP 200.
* Existing PostgreSQL: host 5433; designated acceptance DB
  `xymphony_test_acceptance_20261019`, revision `0037_claim_handoffs`.
* Voice/background workers: no corresponding running Python processes found;
  both health probes exit 1. No duplicates started.
* Existing acceptance account login returned 200. Actual safe API returned 503
  `livekit_not_configured` on voice-token admission, before session lookup/room
  assignment. This code represents a disabled voice gate as well as missing config;
  it does not establish missing LiveKit credentials.
* Existing data remains one user/claim, zero runtime sessions/claim sessions/call
  requests. Test data was rolled back. Normal dev DB was not written or migrated.
* `.env` remains byte-identical to the prior checkpoint. All earlier five frontend
  modifications and the telephone runbook remain untouched by this task.

### Commands: start only missing services

From repository root:

```powershell
Set-Location 'C:\Users\mdsai\OneDrive\Desktop\Xymphony voice\Xymphony-Voice'
.venv/Scripts/python.exe -B scripts/acceptance-20261019.py check
```

Do not restart the healthy API/dashboard or PostgreSQL for metadata preparation.
The missing voice dispatcher can be started in a separate terminal in the safe
profile, without enabling voice or invoking providers:

```powershell
.venv/Scripts/python.exe -B scripts/acceptance-20261019.py voice
```

This does **not** make live voice available; the API gate remains false. The
background worker is optional for this direct conversation/claim-tool path. Start
it only for later local evidence/PDF/background scenarios if still absent:

```powershell
.venv/Scripts/python.exe -B scripts/acceptance-20261019.py background
```

Do not run production Compose, migrations or create/delete databases. For first
browser voice, no SIP/Redis/Egress/ClamAV service or publicly exposed API is required.
ClamAV is still required to accept actual uploaded evidence; do not fake it.

### Later: enable browser voice only after quota/audio authorization

Not executed during this task. Stop only the safe API/voice terminal with Ctrl+C
before replacing it. In each of those two terminals, set the following **process**
configuration (never edit `.env` or enable telephony). A pre-existing safe voice
dispatcher must also be restarted with the approved profile.

```powershell
$env:VOICE_ENABLED = 'true' # ONLY after confirmed quota + audio-processing authorization
$env:TELEPHONY_ENABLED = 'false'
$env:MESSAGING_ENABLED = 'false'
$env:CLAIM_MEDIA_ENABLED = 'false'
$env:CLAIM_AUDIO_STT_ENABLED = 'false'
$env:CLAIM_AUDIO_STT_UPLOAD_AUTHORIZED = 'false'
$env:HANDOFF_ENABLED = 'false'
$env:CORS_ORIGINS = '["http://localhost:3000","http://127.0.0.1:3000"]'
$env:CUSTOMER_PUBLIC_ORIGIN = 'http://localhost:3000'
$env:CUSTOMER_COOKIE_SECURE = 'false'
# API terminal only:
.venv/Scripts/python.exe -B scripts/acceptance-20261019.py api --provider-config
# Separate voice terminal with the SAME configuration:
.venv/Scripts/python.exe -B scripts/acceptance-20261019.py voice --provider-config
```

Existing provider secrets load from root `.env` only in the server processes.
`--provider-config` preserves explicit operator settings; without it the launcher
forces safe gates false. Do not enable this feature simply to clear a test error.
The launcher refuses worker startup with existing pending work; inspect that work,
never delete records or bypass its guard. Close the live terminal or restore the
safe profile after acceptance. Existing dashboard API/proxy URLs stay unchanged.

## Exact preparation sequence — before starting voice

1. Open `http://localhost:3000/login`, using the acceptance database's staff account.
   An account from normal dev is separate. If needed create your own disposable
   acceptance account using the real registration UI; it selects its own project.
2. Claims → register/resume a synthetic claim. Use synthetic name/data and a valid
   fictional E.164 string (e.g. `+14155550128`). This is form validation only; no
   actual telephone number purchase/ownership is required because it is never dialed.
3. Agents → select/create a claims agent, configure provider **Groq**, model
   **openai/gpt-oss-20b**, enable `propose_claim_fields`, save and publish. Review
   `intelligence.models.primary` overrides if present. Use AssemblyAI
   `universal-streaming`, ElevenLabs and the configured voice; do not choose an
   unavailable OpenAI model. Begin with no workflow or KB to bound dependencies.
   Publishing uses provider model listing; do not publish/revalidate without first
   classifying that provider operation. The existing preparation agent/version is
   already published in the original disposable project:
   agent `42c26413-fb60-4f4d-b01d-be50aed6190a`, version
   `61e19c79-c64c-4250-a8cc-91dc517d4d11`.
4. Open its Playground. In that project the exact URL is
   `http://localhost:3000/agents/42c26413-fb60-4f4d-b01d-be50aed6190a/playground`.
   In a different account/project use that account's agent URL instead.
5. Select the published version, **No workflow**, click **New session**. This only
   creates local runtime metadata. Copy its `?session=<UUID>` from the URL.
   Do **not** click Start voice or send text yet: an ordinary Playground session
   has no claim association. Sending text can also invoke a billable LLM.
6. Associate that runtime with the claim through the existing API below. The UI
   currently has no claim selector/binding control. This is the only manual API
   bridge needed; no new runtime/telephony adapter is required. Binding must occur
   **before** the worker starts, because bootstrap installs the bound capability.

### Safe authenticated binding in PowerShell

This writes acceptance metadata through normal authorized APIs, not direct SQL.
It does not assign a room or invoke a provider. Run after verifying the active API
uses the designated acceptance DB with the launcher check. Use the same account
as the browser. Never echo `$auth`, `$headers`, or the password/body.

```powershell
Set-Location 'C:\Users\mdsai\OneDrive\Desktop\Xymphony voice\Xymphony-Voice'
.venv/Scripts/python.exe -B scripts/acceptance-20261019.py check
$credential = Get-Credential -Message 'Acceptance-only staff email and password'
$loginBody = @{email=$credential.UserName; password=$credential.GetNetworkCredential().Password} | ConvertTo-Json -Compress
$auth = Invoke-RestMethod 'http://127.0.0.1:8000/v1/auth/login' -Method Post -ContentType 'application/json' -Body $loginBody
Remove-Variable loginBody,credential
$headers = @{Authorization="Bearer $($auth.access_token)"}
$projectId = $auth.project_id
$claimId = Read-Host 'Synthetic claim UUID from its dashboard URL'
$runtimeId = Read-Host 'New Playground session UUID from ?session='
$base = "http://127.0.0.1:8000/v1/projects/$projectId"
$claimBase = "$base/claims/$claimId"
$runtime = Invoke-RestMethod "$base/sessions/$runtimeId" -Headers $headers
if ($runtime.channel -ne 'playground') { throw 'Use a new Playground session' }
$claim = Invoke-RestMethod $claimBase -Headers $headers
$bindingBody = @{expected_claim_revision=$claim.claim.revision; runtime_session_id=$runtimeId} | ConvertTo-Json -Compress
$bindingHeaders = $headers.Clone()
$bindingHeaders['Idempotency-Key'] = [guid]::NewGuid().ToString('N')
$binding = Invoke-RestMethod "$claimBase/sessions" -Method Post -Headers $bindingHeaders -ContentType 'application/json' -Body $bindingBody
$claimSessionId = $binding.claim_session.claim_session_id
$binding.claim_session | Select-Object claim_session_id,runtime_session_id,status,revision
```

If a request has an ambiguous network outcome, retain the exact body/key and retry
that operation. On 409 refetch and inspect; do not silently overwrite revisions or
bind an already associated runtime to another claim. Check
`GET $claimBase/sessions` if a prior binding may exist. Read-only claims, wrong
projects, duplicate bindings and stale revisions remain server-controlled.

Optionally mark the business attempt `in_progress` using the existing transition:

```powershell
$claim = Invoke-RestMethod $claimBase -Headers $headers
$attempt = Invoke-RestMethod "$claimBase/sessions/$claimSessionId" -Headers $headers
$attemptHeaders = $headers.Clone()
$attemptHeaders['Idempotency-Key'] = [guid]::NewGuid().ToString('N')
$attemptBody = @{expected_claim_revision=$claim.claim.revision; expected_attempt_revision=$attempt.revision; target='in_progress'} | ConvertTo-Json -Compress
Invoke-RestMethod "$claimBase/sessions/$claimSessionId/transitions" -Method Post -Headers $attemptHeaders -ContentType 'application/json' -Body $attemptBody | Out-Null
```

`pending` and `in_progress` associations both permit authorized runtime proposals.
Business claim status is independent; if later review is blocked because the claim
is still registered, use Review Claim → Begin / resume intake review. Browser
start/stop does not perform the telephone orchestrator's business transitions.

## Manual live browser acceptance — only after the quota gate is resolved

- [ ] Confirm the four accounts' actual free quota and approve external synthetic
      microphone processing; keep all telephony/message/recording gates false.
- [ ] Confirm API and voice worker use the same acceptance DB/configuration.
- [ ] Run `health-voice` with the launcher, expect exit 0. Health is not media proof.
- [ ] Open the claim form in one tab and the **bound** Playground runtime in another:
      `/agents/<agentId>/playground?session=<runtimeId>`.
- [ ] Select Voice, then explicitly click **Start voice**. This is the provider-work
      boundary. Allow microphone only at that moment. The code connects to LiveKit
      before requesting the mic, so declining permission is not a zero-usage test.
- [ ] Confirm Connecting → Listening, then say “Hello, introduce yourself briefly.”
      Verify actual transcript and intelligible audible reply, not just UI animation.
- [ ] Say “The incident happened at Synthetic Orchard Road.” Verify real
      `propose_claim_fields` execution and saved `incidentLocation` value/status in
      the claim form. Ask a follow-up to test conversation continuity.
- [ ] Expect transcribing, thinking and speaking states; verify return to listening.
      Partial UI notices are not evidence of a successful provider request.
- [ ] Refresh the claim tab and inspect `GET $claimBase`, its `/operations`, plus
      `GET $base/sessions/$runtimeId/messages`. Verify persisted field/form revisions,
      runtime-proposed operation/turn evidence and messages. A spoken “saved” alone
      does not pass. Confirm proposals did not impersonate operator confirmation.
- [ ] Hold a dirty staff edit while a spoken correction arrives; verify conflict
      preservation, then explicitly resolve it. SSE should trigger canonical GETs.
- [ ] Test short utterance, silence, permission denial, repeated stop/start and
      provider failure only within the approved quota. Do not intentionally make
      paid failure requests without authorization. Verify errors and guard cleanup.
- [ ] Click **Stop voice**: microphone/media detach and runtime becomes paused.
      Starting again reuses the bound runtime but gets a new room as needed.
- [ ] Use **End session** to complete the runtime and inspect its status/errors.
      Do not create a new unbound runtime for the follow-up turn.
- [ ] Separately finish the claim business attempt through its `/transitions` API,
      fetching fresh claim/attempt revisions. Use `completed` only after an
      `in_progress` attempt; a never-started pending attempt can be `cancelled`.
      Do not mark the entire claim completed just to end a browser conversation.
- [ ] Stop the approved worker/API profiles and restore safe configuration.

The current browser component handles permission errors, bounded startup/turn
timers, worker disconnection, reconnection, blocked playback and explicit stop.
Those code paths exist; their real hardware/provider behavior is not established
by this preparation. Runtime conversation text is not a call recording.

## What browser acceptance cannot establish

* PSTN dialing/ringing, SIP trunk/caller ID, Indian-number KYC, carrier routing,
  signed telephone callbacks, billing/reservations and telephone-leg termination.
* Telephone call history/recording/media pipeline: browser sessions appear in
  Sessions/Playground and claim business attempts, **not** as outbound call attempts.
* Real operator SIP takeover: the existing escalation path requires a bound
  telephone attempt. Browser testing cannot claim an audible human takeover.
* SMS/WhatsApp delivery, customer secure-link receipt or customer identity.
* Real scanner acceptance, confirmed PDF/download, private Egress recordings and
  post-call batch audio STT. These remain separate scenarios; do not enable uploads
  or report runtime text as recorded-audio transcription.
* A one-click claims-browser launcher, persisted browser-specific consent record,
  or automatic claim-attempt closure from Stop voice: those UI/lifecycle connections
  are not implemented. Existing API composition is adequate for staff acceptance.

When KYC/carrier access is ready, follow
[the telephone runbook](live-telephony-acceptance-20261021.md) for the separate
authorized SIP/PSTN campaign. Browser evidence supplements it; it does not replace it.

## Tests and evidence from this run

* Added `tests/acceptance/test_claims_browser_voice.py`: existing API session creation,
  idempotent claim binding, stale revision rejection, disabled voice gate/no room,
  zero SIP call requests, actual worker ownership fence and real runtime/tool/SQL
  persistence using a **FakeLLMProvider**. No STT/TTS/media is invoked; data rolls back.
* Focused new tests: 2 passed. Broader runtime-worker/realtime/providers/acceptance
  run: 242 passed, 11 deprecation warnings. Initial new tests had a missing fixture
  import (2 setup errors); importing the existing rollback fixture fixed the harness.
  No production behavior was changed or test assertion weakened.
* Final rerun of that Python selection: 242 passed, 11 warnings. Dashboard claims,
  history and handoff helper tests: 54 passed, 0 failed (mocked browser/fetch data).
  Scoped Ruff and whitespace checks passed. No TypeScript/build rerun was needed
  for this test/documentation-only change; earlier build results are historical.
* Actual local API health/readiness/dashboard HTTP 200; accepted fixture login;
  safe voice admission rejected with 503 before room assignment.
* Actual browser displayed the published v1 and Voice mode, Microphone off and
  disabled Start voice without a session. No session/microphone/media was started.
* Real live STT, LLM, TTS/audio playback, microphone permission, media transport
  and voice-triggered live dashboard updates: **NOT TESTED — quota/authorization**.
* No application/infra/dependency/schema/environment changes, Git integration,
  commit or push. New work is this guide and the focused test module; prior work
  remains present. No destructive Git/database action was performed.
