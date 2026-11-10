# Final safe local readiness — 2026-11-02

## Fresh customer preparation — READY FOR APPROVED VOICE TEST

Preparation only: the remaining single five-minute live-test approval is still
unused. No voice token/room, microphone capture, provider execution, message send
or claim submission was initiated. The user must manually start the prepared
Chrome conversation.

### Fresh associations and real Chrome authorization

- Existing isolated database: `xymphony_test_claims_88f97a4087264903` on local 5433.
  No new database, schema change, migration, reset or alteration of the ended
  claim was needed. `ClaimService.register(Registration(...))` created only the
  new synthetic claim through the supported application service.
- Claim: `a2029d2e-08e9-4f44-9109-507b34f7c90d`;
  reference `CLM-E7B99BD42E5540948434659BCA6D9C71`.
- Project: `9e885e5b-8718-42cd-bf30-6d7da5113f25`, existing synthetic operator
  and tenant; published agent `c7eaa1f8-5163-4002-9d00-acd52bf9b06b`, version
  `dba99197-eef4-4aa7-be74-089249f29006`. Groq model remains
  `openai/gpt-oss-20b`; STT AssemblyAI; TTS Sarvam. No publication/provider probe.
- Claim intake/attempt: `b347e9b9-23a1-4ffb-b8a8-2fd69f20eca0`, **pending**.
  Prepared runtime: `24548f12-fabb-5bb7-ab5c-dae81976b3d6`, **initializing**, no
  LiveKit room. Claim status is **in_progress** after canonical intake preparation.
- Grant: `9a28464f-9b2f-410d-b7c9-64c986d8ca77`. Verified unconsumed, unrevoked
  and unexpired immediately after issuance through `NotificationService.create`.
  Then exchanged **exactly once in native Chrome**, as necessary to verify the
  requested access flow. It is now correctly consumed; the resulting authorized
  customer session is valid and unrevoked. Tokens/cookies were never printed.
  Do not reuse that single-use fragment link or unnecessarily issue another grant.
- Chrome followed the localhost:8002 fixture, captured/scrubbed the token on
  localhost:3002/claims/access, and loaded localhost:3002/claims/current with the
  new reference, canonical fields and "Live updates connected". Its voice control
  says **Microphone off / Resume conversation**. No microphone/start control was
  clicked. The fixture hook calls the existing authorized exchange first, then
  `CustomerIntake.prepare` in that same transaction; it does not mint voice tokens,
  bypass validation, or change a production endpoint/source file.
- Previous completed claim, its form and runtime row match their pre-preparation
  SHA-256 fingerprint. Previous data/lifecycle were not reset or reused.

### Services and bounded approval

Actual loopback checks: API8000 `/v1/health` and `/v1/ready` **200**; fixture API8002
health/ready **200** and `/browser-fixture` **200 text/html**; dashboard3002 customer
route **200** and real Chrome claim load verified; voice-worker health **exit 0**.
Dashboard customer proxy targets **127.0.0.1:8002**; staff API base targets8000;
both APIs use this same isolated database. No general background/notification
worker was started: browser voice persistence/tools/SSE do not require it and
queued test notifications must not be dispatched. SMS/PSTN/media-upload gates
remain disabled.

`tests/manual/approved_voice_fixture.py` is a local-only opt-in acceptance helper.
Its prepared metadata and logs are ignored under `.venv/acceptance-evidence`.
The gate is now **armed, started_at=null**: no time/provider budget has been used.
Only a normally authenticated start for the selected claim may enter the window;
staff or other-claim voice-token operations are refused by the fixture guard.
API8000 voice remains disabled. The fixture API/worker enable voice only for
the armed campaign and revert to disabled on close.

The first manual token request starts a monotonic-clock window. New starts stop
at **270 seconds**, leaving cleanup time; the worker is signalled to drain on
closure and its own process has a **295-second hard exit** fallback. Canonical
`SessionService.stop_session` fences/pauses the selected room. Provider/worker
failures, an unexpected second room/session, expired approval or lost approval
heartbeat fail closed. Pause/resume can reuse only this same runtime and cannot
reset the clock. A closed window cannot be reopened after consumption.

During preparation a Windows state-file sharing violation caused an intentional
fail-closed outcome before any start. Failure metadata was retained; atomic writes
now retry briefly, worker file-read errors disable execution, and the unused
preparation metadata was restored without changing any application records.
Helper tests cover that file-sharing case, monotonic timing, unarmed/closed denial
and both cutoff boundaries. The batch background-launch command was rejected by
automatic approval review before execution; services instead run in separate
managed tool sessions. No execution/security gate was bypassed.

### Verification and handoff

- Approval-window plus real-adapter mocked handoff regressions: **17 passed**.
- Scoped Ruff: **passed**. `git diff --check`: **passed**.
- Prior full offline validation remains recorded below; this preparation did not
  change frontend/application/runtime/provider source, dependencies or env files.
- This task added the manual helper and
  `tests/unit/api/test_approved_voice_window.py`, and updated this report.
- HEAD unchanged at `ac97b37c66188424d966409fcee4769d8acc2c40`; accumulated status
  **15 modified tracked files, 15 untracked files, zero staged files**. All four
  recovery stash hashes and all earlier work are preserved. Nothing committed
  or pushed; original OneDrive checkout and other worktrees were not accessed.

Open **http://localhost:3002/claims/current** in the same Chrome profile/window.
Confirm the new reference above, then manually click **Resume conversation** once
when ready. Grant microphone access yourself if Chrome asks. Speak one short
fictional statement, then wait for audible response. Do not click the fixture's
issue-new-link button again, create another conversation, or submit the claim.
On any failure leave voice stopped; the guard does not authorize another session.

## Additional approved voice test — pre-flight stopped: VOICE TEST BLOCKED

The user approved one additional synthetic customer session, maximum five minutes,
using LiveKit/AssemblyAI/Groq/Sarvam and real Chrome capture/playback. **No portion
of that provider-session approval was consumed:** no voice session, microphone
capture, provider request, SMS or claim submission was initiated in this pre-flight.

Read-only findings in the dedicated acceptance worktree:

- Detached HEAD remains `ac97b37c66188424d966409fcee4769d8acc2c40`; all prior
  modifications/untracked files and four stash hashes remain present; index empty.
- PostgreSQL is reachable on the isolated local fixture database
  `xymphony_test_claims_88f97a4087264903`, port 5433; `SELECT 1` succeeds.
- All six required LiveKit/STT/LLM/TTS credential variables are present; values were
  not printed. The safe fixture profile still has voice disabled.
- The project maps to published version
  `dba99197-eef4-4aa7-be74-089249f29006`, with Groq `openai/gpt-oss-20b`,
  AssemblyAI STT and Sarvam TTS. Project/version/publication checks pass.
- The existing synthetic runtime session
  `8e6c88f3-95cd-53b5-b190-05d59e0efd73` is `completed`, ended, with no LiveKit
  room. No previous active voice session remains in this fixture project.
- API/dashboard ports 8000/8002/3001/3002 had no listeners; no matching serve-mode
  worker was running. Services were not started after the intake blocker below
  was established, and voice was not enabled.

**Blocking lifecycle state:** `CustomerIntake.prepare()` reuses the claim's existing
browser-intake receipt, then rejects completed/terminated/failed runtime sessions
with `409 intake_ended` ("The conversation ended; continue with the review form").
The prior user deliberately ended this conversation. A new connection ID or access
grant does not create a new intake for that same claim. This is established by the
actual persisted session state and backend code; no live start request was sent
to manufacture an HTTP failure. Customer authorization in Chrome was not altered
or bypassed, and no completed session/receipt was reset or deleted.

Accordingly all additional live pipeline/behavior stages are **NOT RUN**: capture,
provider execution, audible playback, claim updates, interruption, pause/resume
and review navigation. There was no new session to clean up and no timing guard
was armed. No claim of new live success is made.

Required next preparation is a fresh isolated synthetic claim/intake and its
proper customer authorization, followed by healthy loopback services and a
verified five-minute stop guard. This differs from the user's instruction to use
the existing authorized Chrome claim; it was not silently substituted. The prior
ended claim and its saved data remain preserved. Only this report was changed
during this pre-flight; no application/environment/migration/history changes.
Fresh regression rerun:
`.venv/Scripts/python.exe -B -m pytest tests/unit/runtime/test_assemblyai_handoff.py tests/unit/runtime/test_live_voice_pipeline.py -q -p no:cacheprovider --tb=short --show-capture=no`
returned **16 passed**. `git diff --check` passes. Accumulated Git status remains
15 modified tracked files, 13 untracked files and no staged files; no commit/push.

## Offline STT handoff correction — HANDOFF FIX VERIFIED OFFLINE

This is the latest engineering status. **Live voice acceptance remains BLOCKED**
until another separately approved microphone/provider session. No additional
LiveKit, AssemblyAI, Groq inference, Sarvam, SMS, or production operations were
performed in this investigation. No customer claim was submitted. Public vendor
documentation was consulted; vendor execution endpoints were not exercised.

### Proven failure boundary and reproduction

The earlier suggestion that Chrome might have displayed only a partial transcript
was incorrect: `RuntimeMediaBridge._publish_client_event` deliberately publishes
`TranscriptFrame` only when `is_final` is true. The real Chrome transcript display
therefore establishes that a final STT event reached the runtime and browser.
The retained log excerpts for runtime session
`8e6c88f3-95cd-53b5-b190-05d59e0efd73` show no `speech_transcript_forwarded`;
the previously inspected SQL state had no turn receipts or conversation messages.
No missing agent mapping, Groq inference rejection, or TTS rejection was established
by that evidence. The retained logs are incomplete and contain no raw vendor
payloads; the exact timing of every historical cancellation remains unverified.

**Deterministically reproduced defect:** the AssemblyAI adapter yielded a final
vendor `Turn` to the runtime, but continued waiting for its audio sender. That
sender was waiting on the runtime microphone-input queue, whose EOF came only
from a separate local VAD end. The runtime's assistant pipeline waits for the
STT iterator to finish. Consequently a recognized vendor-final utterance could
remain stuck before turn admission/context assembly/LLM dispatch, despite the
browser already displaying its transcript. Further speech could cancel it first.

Before application changes, two new cases (ordinary final and replayed final)
failed waiting for the mocked LLM invocation. They use the actual AssemblyAI
`TurnEvent` model, real STT and Groq adapters, actual orchestrator and media bridge,
with SDK transport/completions mocked. No local VAD end is injected before the
expected assistant response. This recreates the demonstrated handoff gap without
network traffic, microphone access, synthetic production messages, or fake live
success claims.

### Minimal correction and preserved behavior

- `packages/providers/src/xymphony_providers/assemblyai_stt.py`: recognize the
  concrete AssemblyAI `end_of_turn` as its utterance boundary. Stop its pending
  audio reader with a bounded wait, send normal session termination, await
  cleanup, then finish the STT iterator. Preserve concurrent sender errors and
  surface SDK errors delivered during termination. Ignore duplicate/formatted
  events for already-final vendor `turn_order` values. Emit content-free
  `transcript_final_received` diagnostics for future correlation.
- `packages/agent-runtime/src/xymphony_runtime/runtime.py`: classify exceptions
  occurring after STT completion as handoff/turn failures rather than reporting
  every such exception as an STT-stream failure. Existing safe error events reach
  the client; ownership details and vendor text are not exposed.
- Generic STT segment-final behavior and transport VAD ownership are unchanged.
  An initial broader runtime-level approach failed two existing VAD assertions;
  it was replaced with the adapter-specific correction. Those assertions were
  preserved and now pass. AssemblyAI documents `end_of_turn`, rather than
  `turn_is_formatted`, as its turn-completion signal:
  https://www.assemblyai.com/docs/universal-streaming/turn-detection
- No authentication, customer isolation, claim-binding, execution fence, provider
  model selection, shared contract, schema, dependency or environment file changed.
  The published model remains `openai/gpt-oss-20b`.

The existing transaction architecture is retained: turn admission/running receipt
and input hash commit before dispatch; the recognized input plus canonical claim
context reach the LLM; the user/assistant message exchange and completed receipt
commit together after successful output processing. No new persistence path or
duplicate pre-inference user message was introduced.

### Regression evidence and validation

- `tests/unit/runtime/test_assemblyai_handoff.py` (new): 10 cases exercise real
  adapter orchestration, exactly one LLM call, correct configured model/context,
  normalized response, user/assistant persistence, TTS text/audio dispatch,
  duplicate-final filtering, late local VAD end, next-turn history, partial/late
  events after cancellation, cancellation during inference, STT/inference/TTS
  errors, termination-time callback errors and admission failures. A new
  termination-error case also failed before the corresponding error-propagation
  correction. All provider boundaries are mocked.
- `tests/integration/claims/test_speech_handoff.py` (new): actual disposable SQL
  fixture verifies claim-scoped context and running admission before dispatch,
  exactly one committed user/assistant pair, correct organization/session/turn
  association, and a completed receipt. Existing databases are not reset or
  truncated; the established fixture creates and retains a uniquely named
  `xymphony_test_claims_*` database. It does not contact external providers.
- `apps/dashboard/app/lib/voice-session.test.mjs`: added an actual component-handler
  regression for transcript -> processing -> sanitized provider error, with no
  duplicate token request or claim submission.
- `.venv/Scripts/python.exe -B -m pytest tests/unit -q -p no:cacheprovider --tb=short --show-capture=no`:
  **1,149 passed, 2 existing deprecation warnings**, including runtime/realtime,
  provider, API and reliability tests. Existing assertions were not weakened.
- `.venv/Scripts/python.exe -B -m pytest tests/integration/claims/test_speech_handoff.py tests/integration/claims/test_runtime.py tests/integration/claims/test_browser_intake.py -q -p no:cacheprovider --tb=short --show-capture=no`:
  **32 passed, 5 existing deprecation warnings**, using the isolated SQL fixtures
  and mocked providers. No existing application database was reset or truncated.
- Frontend `node --test app/lib/*.test.mjs`: **88 passed**.
- `npm exec tsc -- --noEmit --incremental false`: **passed**.
- `npm run lint`: **0 errors, 1 existing warning** at agent voice page line 88.
- Targeted mypy for the two changed application files: **passed**.
- Scoped Ruff and `git diff --check`: **passed**.
- The prior Windows `.next/standalone` `EBUSY` did not recur. No locked directory
  was manually deleted and no process was killed for this build. Default
  `npm run build` instead failed on Turbopack resolution of the existing
  cross-workspace `sarvam_voices.json` import, despite the tracked file existing.
  `npm run build -- --webpack` **passed**, including compilation, type checking,
  static generation and standalone output. No Next config or dependency change
  was made to hide the default-builder limitation.

This task changes the two application files, two new regression files, the
frontend regression file and this report only. Prior modifications and untracked
files are retained. Detached HEAD remains
`ac97b37c66188424d966409fcee4769d8acc2c40`; index remains empty; all four recovery
stash hashes remain unchanged. Original OneDrive checkout and other worktrees
were not accessed. No stage, commit or push occurred.
Final accumulated Git status: **15 modified tracked files, 13 untracked files,
zero staged files**, including all prior pending work and this task's additions.

**Remaining acceptance:** after renewed explicit approval, a real Chrome session
must verify final-transcript forwarding, actual Groq/Sarvam execution, audible
speaker playback, claim-field updates and interruption/recovery. Mocked dispatch
and generated test PCM do not prove any of those live/acoustic results.

## Real Chrome voice attempt — latest outcome: VOICE TEST BLOCKED

This section supersedes earlier draft-only/no-microphone statements below. The
user approved one synthetic voice session lasting at most five minutes, including
LiveKit, AssemblyAI, Groq and Sarvam usage. No SMS or claim submission was approved
or performed. The existing local published version and mapping were preserved.

**Proven initial cause:** the isolated fixture profile had `VOICE_ENABLED=false`
and no enabled LLM providers, intentionally retained from the earlier offline-only
approval. The customer voice-token endpoint rejected startup with HTTP 503,
`livekit_not_configured`, message `Browser voice is disabled or unavailable`.
`VoiceSession.start()` requests this token before LiveKit connection and microphone
publication, explaining why Chrome did not show a microphone prompt. This was
not evidence that Chrome lacked microphone support.

**Focused change:** `tests/manual/resume_customer_fixture.py` now accepts explicit
`--approved-voice-test`, enabling voice and Groq only in that process. It retains
the existing loopback/test-database checks, normal customer authorization, and
disabled message-sending policy. No environment file or application/runtime/provider
source was changed for this investigation. Default startup remains voice-disabled.

**Actual browser/provider evidence:** the customer clicked in native Chrome and
reported working transcription but no audible assistant response, then deliberately
clicked End conversation and review. Worker logs identify the configured published
version `dba99197-eef4-4aa7-be74-089249f29006`, LiveKit speech input and AssemblyAI
transport/session establishment, speech boundaries and completed/cancelled turns.
Chrome accessibility showed `You said: Hello.`. There was exactly one synthetic
runtime session, `8e6c88f3-95cd-53b5-b190-05d59e0efd73`, started at 10:34:27 UTC.
Its persisted state was `completed`, with no live room, valid customer authorization,
zero durable turn receipts and zero conversation messages. Some browser room
generations changed within that same runtime session; this is not evidence of
multiple distinct runtime sessions or successful assistant turns.

**Remaining failure:** recognized microphone input did not produce a verified
assistant pipeline handoff. Retained logs contain no `transcript_finalized` or
`speech_transcript_forwarded` for the captured intervals. The runtime only forwards
nonempty final transcript frames to its assistant pipeline. This identifies the
boundary requiring further diagnosis, not the exact cause of absent final frames.
Partial transcript display must not be presented as completed STT-to-LLM execution.
Groq inference, Sarvam synthesis, audible speaker output and agent-driven claim
updates remain UNVERIFIED/FAILED acceptance criteria. Worker shutdown also logged
`PermissionError`; its security-safe logger omits the exception message, so its
exact guard cannot be established from that log. Room/customer/assignment guards
can all raise this type; no security guard was weakened or guessed away.

The user ended the conversation within the approved window. The identified test
worker was stopped and the fixture API restarted without the opt-in flag, logging
`voice_enabled:false`; readiness returned HTTP 200. No further live attempt was
made. The normal dashboard remains on localhost:3002. Another provider/microphone
attempt requires a fresh explicit approval; leave voice stopped meanwhile.

Fresh checks in this investigation:

- Focused browser-intake integration plus AssemblyAI and Sarvam unit tests:
  **86 passed, 5 warnings** (isolated test databases/mocked provider operations).
- Speech-runtime/media/realtime regression subset: **32 passed**.
- Strengthened `tests/integration/claims/test_browser_intake.py` to assert the
  exact disabled-gate 503 code and message as well as absence of side effects;
  rerun: **1 passed, 3 warnings**. This is the only tracked test edited this turn.
- Frontend helper/lifecycle suite: **87 passed**; the focused voice subset was
  **26 passed**. These tests do not prove live audio or acoustic playback.
- TypeScript `npm exec tsc -- --noEmit --incremental false`: **passed**.
- Focused ESLint for VoiceSession and the customer form/review: **passed**.
- Ruff for the resume harness and `git diff --check`: **passed**.
- Production `npm run build`: **BLOCKED**, Windows `EBUSY` while removing
  `.next/standalone`. No unrelated process was terminated or generated directory
  deleted to force a pass. This does not establish a compilation regression.

Retained content-safe worker output is ignored local evidence under
`.venv/acceptance-evidence/voice-session-retained.log`; initial terminal output was
truncated, so retained excerpts are not a complete execution trace. All four
recovery stash hashes and detached HEAD ac97b37c66188424d966409fcee4769d8acc2c40
remain unchanged; index remains empty. Original checkout and other integration
worktree were not accessed. No commit or push was performed.
Final accumulated status: 12 modified tracked files, 11 untracked files, zero
staged files. All pre-existing work was retained.

## Chrome fixture 404 and actual browser verification — latest update

Observed the actual Chrome address/accessibility document:
`http://localhost:8002/browser-fixture.` contained a trailing period. That exact
path reproduced JSON 404; `/browser-fixture` returned 200 text/html on both
localhost and 127.0.0.1, with both fixture routes in OpenAPI. Listener inventory:
8002 PID 44964 was the correct acceptance resume harness; 8000 PID 40772 was
the ordinary API; 3002 PID 6408 was Next dev dashboard; no 3001 listener.
No port change or stopped fixture explained this particular 404.

After correcting Chrome's URL, real Chrome exposed a separate fixture-only
form-navigation problem: its first button returned `Local fixture origin required`.
The token-free form page's `Referrer-Policy: no-referrer` made Chrome's navigation
POST origin opaque. Changed that page to `same-origin`, retaining no-store and
retaining `no-referrer` on the token-bearing redirect. Origin validation and
production customer authentication/CSRF were not relaxed. Added the page-policy
assertion to the fresh-grant regression. Restarted only the identified fixture
listener; current PID 19120 serves the corrected route on loopback 8002.

**Verified in real native Google Chrome**, without a simulated browser:
first fixture button issued/followed a fresh grant; fragment captured and scrubbed;
second Open my claim button exchanged it and loaded `/claims/current`; edited
incident location to fictional `Synthetic Chrome verified road`; Save displayed
`Saved to the server.`; full Ctrl+R reload retained authorization and saved value;
Review Claim showed that value and incomplete submission remained disabled.
Microphone stayed off; no voice, SMS, uploads or submission. This supersedes the
earlier Chrome-automation-blocked status for these particular checks.

Fresh-grant regression **1 passed**, 3 warnings; scoped Ruff and diff checks
passed. Prior HTTP proxy exchange/save/reload/review results remain separate
evidence. Only `tests/manual/fresh_customer_fixture.py`, its regression test
and this report changed in this continuation. No unrelated fixes or route alias
for a misspelled URL. All four recovery stashes unchanged; nothing staged,
committed or pushed. Local screenshot:
`.venv/acceptance-evidence/chrome-review-verified.jpg`.

Confirmed working entry: `http://localhost:8002/browser-fixture` (no final dot).
Chrome is already authenticated at `http://localhost:3002/claims/current`;
that same tab can resume without exchanging the spent link again. A deliberate
fixture click issues another fresh single-use link when needed.


## Customer fixture consumed-link repair — latest update

Reproduced the user's actual request through dashboard port 3002:
`POST /v1/customer/access/exchange` returned **401 customer_access_invalid**.
The served fragment token's SHA256 matched the correct synthetic claim/project
row in `xymphony_test_claims_88f97a4087264903`. The grant was unexpired and
unrevoked but **already consumed**. The fixture cached one token at startup;
the previous API resume retained the same HTML, so every subsequent visitor
was directed back to that exhausted credential. This was fixture reuse, not
a cookie-domain or tenant mismatch, and the application correctly rejected it.

The fixture now renders a no-store form instead of exposing a cached link.
A deliberate same-origin POST `/browser-fixture/open` uses the existing
NotificationService/authorization/hash/encryption/revision rules to create a
fresh expiring single-use grant for the fixed synthetic claim, then returns
303 to `http://localhost:3002/claims/access#token=...`. That fragment goes through
the normal deliberate Open my claim exchange; validation is never bypassed.
Wrong origins are rejected. Old customer sessions are not unexpectedly revoked.
Only test-harness code installs these routes; production routes are unchanged.
No send worker operates on this DB; queued synthetic notifications are not sent.

Restart command preserving existing claim, published version and mapping:

```powershell
.\.venv\Scripts\python.exe -B -m tests.manual.resume_customer_fixture
```

The new test-only resume launcher uses ignored `.env.customer-fixture`, verifies
the isolated DB prefix/loopback port, restores the existing synthetic identity
and claim, and starts the API on loopback 8002. It does not migrate, replace the
database, publish another version or enable voice. The normal new-DB harness
also uses the fresh-link issuer (special review-evidence mode remains separate).

Fresh validation:

- `pytest tests/integration/claims/test_fresh_browser_fixture.py -q -p no:cacheprovider --tb=short --show-capture=no`:
  **1 passed**, 3 warnings. Real isolated SQL verifies two distinct fresh tokens,
  correct association and hashing, each first exchange 200, reuse 401 and wrong
  origin 403. No security assertion was weakened.
- Current running services via the real dashboard proxy: exchange **200**,
  claim GET **200**, CSRF/context/revision-authorized correction **200**, reload
  retained value, final-review GET **200**. Session cookie HttpOnly, path
  `/v1/customer`, SameSite Strict; readable CSRF cookie path `/`, SameSite Strict;
  Secure false only in the existing loopback HTTP development profile. No
  explicit cross-domain cookie, authorization or CSRF relaxation.
- A further fresh grant was issued and left unconsumed. The user-facing fixture
  button will itself issue another fresh grant, so it does not depend on the
  token consumed by technical verification. Neither raw token nor cookie values
  are persisted in these reports or logs.
- Chrome was discovered as a running native browser. The computer-use safety
  system stopped automation because it could not establish the current Chrome
  URL sufficiently to enforce its policy. **Real Chrome interaction is NOT
  VERIFIED.** No alternate browser was substituted to claim Chrome success,
  and no safety barrier was bypassed. HTTP verification above is separate.

Files in this repair: `tests/manual/fresh_customer_fixture.py`,
`tests/manual/resume_customer_fixture.py`, `tests/manual/claims_browser_server.py`,
`tests/integration/claims/test_fresh_browser_fixture.py`, and this report.
No frontend/API production/authentication source changed. Recovery stashes and
previous work preserved; no commit/push/staging, voice, microphone, messages
or submission. In Chrome open a new tab at `http://localhost:8002/browser-fixture`
(hard-refresh an already open fixture page), click Open isolated customer claim,
then Open my claim. Do not reopen old copied grant links. Resume later in that
same browser via `/claims/current`; deliberate fixture clicks create new grants.


## Approved Groq availability and isolated publication — latest update

The user subsequently authorized exactly one authenticated Groq model-list
request and local publication/mapping if successful. This update supersedes
draft-only/missing-mapping statements in the historical local-readiness section.

**PASSED:** exactly one `GET https://api.groq.com/openai/v1/models`, HTTP 200,
using the repository's OpenAI SDK/Groq base URL and configured Bearer API key,
8s timeout, zero SDK/transport retries, redirects off. The normal
`AgentService.publish_version` operation performed this actual check. A scoped
transport guard allowed only one GET to that exact endpoint; it rejected any
additional/different request. No mocked availability result, direct published-row
write, inference, chat-completion, OpenAI, LiveKit, AssemblyAI, Sarvam or Twilio
request was involved. Credential values were never printed or saved as evidence.

Available model IDs returned:

```text
allam-2-7b
canopylabs/orpheus-arabic-saudi
canopylabs/orpheus-v1-english
meta-llama/llama-prompt-guard-2-22m
meta-llama/llama-prompt-guard-2-86m
openai/gpt-oss-120b
openai/gpt-oss-20b
openai/gpt-oss-safeguard-20b
qwen/qwen3.8-27b
whisper-large-v3
whisper-large-v3-turbo
```

Retained the prepared **`openai/gpt-oss-20b`**, which passes existing local
strategy validation and appears in this actual account response. Other returned
models are not all chat/tool models; their presence is not permission to switch
providers or proof of inference capability. No inference was used to test it.

Normal authenticated local ASGI publish endpoint returned 200, then authenticated
GET returned 200. Isolated fixture DB remains
`xymphony_test_claims_88f97a4087264903`, project
`9e885e5b-8718-42cd-bf30-6d7da5113f25`, agent
`c7eaa1f8-5163-4002-9d00-acd52bf9b06b`. Version
`dba99197-eef4-4aa7-be74-089249f29006` is now **published** with config hash
`d993fa9b10036e4d7acce7da9a3cac2d1e5f55a5fb3dd77773684f068b34128f`.
Only that local synthetic version changed; no production publication or mapping.

Created ignored `.env.customer-fixture` with this exact DB and
`CUSTOMER_VOICE_VERSIONS` project-to-version mapping. The main root `.env` keeps
its distinct designated-DB configuration. All voice/messaging/calling/media/
upload/handoff gates remain false. No secret is placed in tracked documentation.

Resumed the fixture API on loopback 8002 using the same existing database and
existing fixture page retained only in memory, preserving its grant/session records.
This avoids rerunning the harness's database/draft creation. Its transient staff
JWT signing key changed, so staff may sign in again; customer opaque sessions
are database-bound. The API asserted its effective mapping at startup. A normal
staff login and live GET of the exact mapped published version returned 200.
There is no supported mapping-inspection endpoint: mapping loading was verified
locally and its target through authorized API reads, without inventing an API
or making a voice-token mutation. The idle voice dispatcher was moved to the
same isolated fixture profile and its health check passed. The background send
worker stays separate; no fixture notification was dispatched.

Fresh regression command:

```text
.venv\Scripts\python.exe -B -m pytest tests/integration/claims/test_acceptance_draft.py tests/integration/claims/test_browser_intake.py tests/unit/providers/test_groq_llm.py -q -p no:cacheprovider --tb=short --show-capture=no
```

**30 passed, 5 warnings.** These are offline/mocked regressions using separate
fresh isolated test databases, including authorization, wrong-project version,
revision/submission logic and Groq adapter cases. They do not generate another
live Groq request or operational submission. Private local evidence of the one
approved request/publication is `.venv/acceptance-evidence/groq-approved-publication.json`;
it stores response status/model IDs and local identifiers, never credentials.

**Next stage:** the published agent and mapping are prepared. A bounded live
voice pilot still requires separate approval for provider usage and deliberate
microphone access; only then enable the browser-voice/Groq execution profile
and restart the relevant processes. No voice session was created now. Real
provider audio quality/authentication, acoustic acceptance, remote cleanup,
full malware scanning, Twilio readiness and durable operational submission
remain unverified or blocked as previously documented.

Final checks: the fixture DB has one active healthy voice-dispatcher lease and
**zero voice sessions**. The existing grant is valid and unrevoked but has
already been exchanged, with one customer session present. Do not reopen the
single-use link or rotate access unexpectedly; resume `/claims/current` in the
same authorized browser. No customer grant/session was created or revoked by
this task. All four recovery stash hashes remain unchanged. HEAD remains
`ac97b37c66188424d966409fcee4769d8acc2c40`, 11 modified tracked and 8 untracked
paths, empty index; only the two report files changed in tracked-content scope
during this task. Ignored profile/evidence and local DB publication are described
above. No commit/push, production changes or disallowed provider operations.

## Earlier local-readiness checkpoint (historical)

**READY FOR MANUAL TESTING of local customer intake only.** This is explicitly
not readiness/approval for the complete live voice-to-submission journey.
Remaining voice publishing, provider requests, physical microphone, SMS and
durable operational submission gates must be approved individually.

## Repository and boundaries

Exclusive working directory: `C:\Users\risha\AppData\Local\Xymphony-Voice\worktrees\voice-claim-acceptance`.
Detached HEAD remains `ac97b37c66188424d966409fcee4769d8acc2c40`.
Initial tree: 10 modified tracked files, 5 untracked files, empty index,
four recovery stashes. All preserved. No original OneDrive checkout or prior
integration worktree access was performed in this continuation.
No production source, provider code, contracts, schema/migration, dependency
manifest or lockfile was changed. No commit, push, reset, clean or staging.

## New local work and measured outcomes

### Real scanner boundary — partial, not full malware acceptance

Downloaded official `clamav/clamav:stable`, pinned observed digest
`sha256:6d87c712e3391e13c1ba6e05dfb074d4b1ddb5a6834b23bb9da990d2a4ef042a`.
Public software-image download is local dependency installation, not a voice,
messaging or credential-authentication request. No provider credential was sent.

Host free memory measured approximately 287 MiB on initial inspection, below
the official full-signature recommendation of 3 GiB+. Starting a full-signature
daemon under this pressure is not safe. Rather than fabricate a clean scanner,
ran a deliberately limited actual ClamAV 1.5.4 daemon in a read-only container,
128 MiB memory limit, half CPU, tmpfs-only configuration/database, loopback
3310. It used **only one test-specific EICAR MD5 signature**, not the normal
vendor signature database. No real customer documents or host malware files.

Using the application's actual `evidence_files.scan` and `EvidenceSettings`:

1. Harmless synthetic bytes -> **clean**.
2. Standard 68-byte EICAR test payload, verified MD5
   `44d88612fea8a8f36de82e1278abb02f` -> **infected**.
3. Closed loopback port -> **unavailable**, fail closed.
4. VERSION command confirmed actual ClamAV 1.5.4.

This proves real engine/INSTREAM compatibility and a test-signature positive,
**not production malware-detection coverage**. Timeout/malformed/error handling
remain covered by the existing protocol tests. The limited daemon was stopped
after the bounded test, container retained. `CLAIM_SCANNER_HOST` was not pointed
at it. It must never be used to approve evidence. No normal-signature scanner
acceptance, actual full evidence acceptance or physical phone upload is claimed.

Smallest remaining local scanner action: establish >=3 GiB additional available
memory (without killing unidentified applications), then start the pinned official
image with its normal updated signature database on a private/loopback service;
verify real verdicts before setting the application's scanner host. No disabling
of security, endpoint protection, scan policy or document restrictions is proposed.

### Safe voice draft preparation

Added `tests/manual/acceptance_voice_draft.py` and opt-in `--voice-draft` to the
existing isolated browser harness. It uses existing `AgentService.create_agent`
and `create_version`, validated `AgentVersionCreateRequest`, and the fixture's
actual synthetic project. It creates **draft**, never published:

- Groq `openai/gpt-oss-20b`, proposed 512 output-token parameter.
- AssemblyAI `universal-streaming` (existing local SDK alias).
- Sarvam `bulbul:v4-flash`, `simran_en_customer`, `en-IN`, `pcm_16000`, streaming.
- Enabled `propose_claim_fields`, instructions to preserve customer corrections,
  ask only applicable missing fields and never submit or promise coverage.

These are prepared draft bindings, not verified account capabilities or approved
live voice. No invented version IDs or direct published-row insertion. The
regression creates/reloads the actual draft through isolated PostgreSQL and makes
any call to `groq_model_available` raise, proving draft setup does not probe.
`AgentService.publish_version` does call Groq's models endpoint for this binding;
there is no supported fully offline real Groq publish. It was not invoked,
mocked to force success, bypassed or replaced with a different provider. Mapping
an unpublished draft would fail authorization, so mapping remains empty.

The first draft preparation diagnostic used an old fixture/project expectation
and failed a read-only assertion without committing data. The first new harness
launch as a file then found `tests` was not importable. Correct startup is the
module invocation below, which includes the repository package root naturally;
no arbitrary PYTHONPATH or application workaround was introduced. Failed fresh
fixture databases are retained, not reset or deleted.

## Current infrastructure and customer fixture

PostgreSQL container healthy. Dedicated acceptance DB remains
`xymphony_test_acceptance_20261019`, schema `0037_claim_handoffs`. No development
database changes. Voice/background health checks returned exit 0. Current job
system/admission uses PostgreSQL; Redis is not a required component.
General API/dashboard use 8000/3000. Synthetic fixture API/dashboard use
8002/3002 and remain distinct. No message worker is attached to the fixture DB.

Fresh harness setup creates a new uniquely named retained synthetic database,
the existing synthetic staff/customer/project and one-use access grant, plus
the opt-in voice draft. Queued fixture notification is never sent. Existing
fixture databases and their edits are preserved. Restart only the positively
identified harness processes, never another occupied port's process.

Correct command from acceptance root:

```powershell
.\.venv\Scripts\python.exe -B -m tests.manual.claims_browser_server --voice-draft
```

Browser entry: `http://localhost:8002/browser-fixture` -> **Open isolated customer
claim** -> **Open my claim**. Use localhost consistently and the same browser
session for cookie access. Do not reuse a consumed one-use link; subsequent
refresh/resume uses the cookie. The fresh handoff link must be left unconsumed.
No synthetic intake is durably submitted by setup.

## Security, voice, Twilio and remaining gates

Existing authorization design retained: hashed, expiring/revocable single-use
grants; HttpOnly claim cookies; session/claim context, Origin and CSRF checks;
server-side validation; expected revisions; dirty-edit preservation; canonical
SSE refresh and idempotent request receipts. Staff APIs still require staff
JWT/project membership. Customer voice cannot choose agent/version/runtime IDs.
Ending/reviewing/saving does not submit. Current review blocks unconfirmed,
incomplete or unsettled intake. No new security defect was established requiring
changes to these contracts. Offline security tests are not exhaustive penetration
testing or proof of deployed TLS/cookie configuration.

LiveKit/AssemblyAI/Groq/Sarvam and Twilio SID/auth token/sender are present in
ignored acceptance config (previous run). No vendor authentication/connectivity
or live microphone/audio is newly verified. Safe/off gates retained. The real
voice path can update fields via the validated claim tool and canonical event
refetch; its physical/audio integration is not established by the mock tests.

Twilio uses outbound API-key SID/secret; the Account SID/Auth Token is not an
automatic fallback. The latter validates webhook signatures. Sender formatting
was verified previously, not its ownership/routing. Still missing: API-key SID/
secret, approved destination/consent/country policy, budgets and reachable HTTPS
customer/callback origin. Account capabilities, India route/trial restrictions
and cost remain unknown. No send, lookup, auth request, public tunnel, message
queue drain or live callback operation was performed.

Before the full requested manual journey, approve these actions separately:

1. One Groq model-availability request to publish the exact **local synthetic**
   draft (no production publish); record actual version/project/config hash,
   then configure the corresponding isolated server mapping.
2. Priced bounded LiveKit/AssemblyAI/Groq/Sarvam voice campaign, exact count,
   duration, quota/budget and cleanup conditions from the consolidated plan.
3. Deliberate browser microphone permission, spoken fictional answers and
   physical speaker/headphone feedback. No audio capture before that approval.
4. Real scanner with normal definitions after memory headroom; then synthetic
   evidence upload/review/download. No real customer documents.
5. One explicitly identified synthetic snapshot submission and bounded replay
   verification into platform review, not insurer filing.
6. Separately, any Twilio authentication and one exact-recipient/message SMS
   with final sender/body/callback/count/cost approval. No guessed recipient.

No billed-generation cost estimate or account quota is invented. Credentials
being present does not grant permission to use them externally.

## Tests, quality and evidence

Reused most recent expensive checks because production app code did not change:
1,365 unit/claims passed; 48 reliability/rollback passed; 87 frontend passed;
TypeScript, production build, 237-file mypy and Ruff lint passed. These are
**previous-run outputs**, not newly rerun suites in this continuation. The 36–37
untouched formatting-drift files and existing dashboard lint warning remain;
no blanket source formatting or assertion suppression.

Fresh verification:

- `.venv\Scripts\python.exe -B -m pytest tests/integration/claims/test_acceptance_draft.py tests/unit/api/test_claim_documents.py -q -p no:cacheprovider --tb=short --show-capture=no`:
  **9 passed, 4 warnings**. New draft test and existing scanner/PDF tests.
- Actual ClamAV adapter commands above: **3 assertions passed**, version verified.
- Scoped Ruff for three changed/new Python helper/test files: **passed**.
- `scripts/acceptance-20261019.py health-voice` and `health-background`: **exit 0**.
- `git diff --check`: final verification below.

Previous browser save/reload, validation/review and five responsive widths remain
valid prior-run evidence; no physical voice is inferred. This continuation
checks fresh fixture readiness/staff authorization without consuming its final
customer link. Generic parent DB tests still cannot safely truncate the existing
`xymphony_test`; isolated claims equivalents cover selected platform cases.

## Changes and final handoff

Only this continuation's additions/edits:

- `tests/manual/acceptance_voice_draft.py` (new, draft-only local setup).
- `tests/manual/claims_browser_server.py` (opt-in helper integration).
- `tests/integration/claims/test_acceptance_draft.py` (new, real SQL regression).
- This report and the current addendum to the consolidated live plan.
- Local pinned ClamAV image/container; test-only daemon stopped afterward.

All prior pending files/stashes preserved; original/protected migration and
separate integration worktree not accessed. Final HEAD unchanged, index empty.
Final tree: 11 modified tracked paths and 8 untracked paths including this report;
all are intentional accumulated frontend/tests/docs work. No secrets, environment
files, generated container data, dependency changes or provider code staged.
No commit/push performed.

User can manually test secure access, claim editing, saved-state refresh,
requirements and review locally. **Do not press Start Claim or submit yet**:
the complete voice-to-submission journey still needs the gates above. No claim
of real scanner coverage, natural acoustics, remote cleanup, SMS delivery or
durable operational acceptance is made.

Final service verification: API readiness, dashboards, fixture readiness and
normal synthetic staff login returned 200. Authorized staff agents/claims reads
returned 200. An initial diagnostic selected the unrelated seeded default
project and received the correct scoped 404; no application fix was needed.
Fresh fixture DB: `xymphony_test_claims_88f97a4087264903`; project
`9e885e5b-8718-42cd-bf30-6d7da5113f25`, agent
`c7eaa1f8-5163-4002-9d00-acd52bf9b06b`, draft
`dba99197-eef4-4aa7-be74-089249f29006`. SQL verified one draft, no published
version and one valid unconsumed grant. All four stashes are unchanged.
Limited scanner container is stopped, not OOM-killed.
