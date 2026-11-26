# Browser voice reliability implementation — 22 October 2026

Continuation: [26 October interruption/pronunciation fixes, fresh validation and
proposed experiments](voice-interruption-pronunciation-20261026.md). Results below
remain the historical 22 October checkpoint; they are not fresh validation.

## A. Executive summary

**Verdict: not ready for acceptance. Automated correctness is substantially
verified; live false interruption, pronunciation and capacity remain blockers.**

The browser ownership, lifecycle fencing, cancellation, output delivery,
provider cleanup, recovery and diagnostic changes below have automated coverage.
They are not proof of production availability or smooth microphone-to-speaker
conversation. No standalone provider probe or automated paid retry was made.
The operator performed the authorized synthetic browser test described below;
it made real provider requests. Historical successful turns are not acceptance
of these new changes.

The original six pending files were preserved and extended. No dependency,
migration source, Compose, published version, credential or `.env` change was
made. No Git commit, push, branch change or remote synchronization was performed.
M11 remains deferred; M1–M10 external acceptance is still incomplete.

The human is available to test. Automatic approval review rejected the command
enabling the browser-voice provider profile, reporting only `blocked by policy`.
The rejected command did not execute. Safe-profile startup succeeded instead.
The operator subsequently ran the supplied local commands. Read-only inspection
of both running processes at 20:24 UTC confirmed browser voice enabled, all six
other gates false, acceptance DB selected, Sarvam key present and pace 0.95.
The controlled human retest produced clear audio but an unintentional
interruption, a pronunciation complaint and a later normalized LLM rate limit.
API and voice were subsequently restored to the safe/off profile.

## B. Original findings V01–V14: correction and evidence

These IDs refer to the preceding architecture audit, not the older physical
acceptance cases also named V01–V10. Source references below are repository-relative
and refer to this uncommitted checkpoint.

| Finding / original severity | Root cause and correction | Automated evidence | Remaining acceptance / risk |
|---|---|---|---|
| **V01 High — exclusive browser ownership** | Random identities and a shared room allowed competing microphones. A client-generated connection UUID now identifies one attempt; row-locked room assignment admits one owner. Same-attempt retries reuse identity/room; another attempt conflicts. Transport accepts only that identity and one microphone track. Stop carries the expected room. | `tests/reliability/test_voice_ownership.py:26`, `test_voice_http.py:64`; concurrent independent PostgreSQL transactions, real route/token generation with synthetic credentials. | Two real browsers/WebRTC publishers have not been exercised. No takeover control was added; explicitly stop the owner or let an unassigned attempt expire. |
| **V02 High — stale teardown** | Session lifecycle writes lacked the expected room. Scoped repository updates, worker guards, failure reporting and browser stop now compare room as well as assignment ownership. | `test_voice_ownership.py:52`, `:62`, `:76`, `:166`; old stop/repository/heartbeat/release/failure cannot damage a replacement. | Real process loss during media playback remains untested. |
| **V03 High — gate enforcement** | Only token admission enforced voice policy. `VoicePolicy` now protects dispatcher, worker entry/bootstrap and voice provider dispatch; text providers remain independent. Public session creation rejects caller-assigned rooms. | `tests/unit/api/test_voice_policy.py`, `tests/unit/providers/test_admission_cancellation.py:36`, `test_voice_http.py:85`. | Configuration is process-local. Changing environment requires restarting API/voice worker; it is not a global dynamic kill switch. |
| **V04 High — DB-delayed interruption** | Receipt settlement preceded queue clear. Cancellation now invalidates local turn/tokens, emits interruption and clears output before asynchronous durable settlement. New capture does not wait for SQL admission. | `tests/unit/runtime/test_reliability_boundaries.py:20`, `:229`; blocked SQL cannot delay local clear/capture. | Human audible stop latency has not been measured. The browser/network can already hold audio; local clear is not proof of immediate speaker silence. |
| **V05 High — overlapping pipelines/TTS state** | Cooperative cancellation did not own all tasks; one Sarvam stream could clear another stream's cache. Pipeline tasks and settlement are tracked/joined; old streams clean up only their own audio references. | Blocked-LLM cancellation test, Sarvam overlap/cancellation tests, actual worker/bootstrap fake-media SQL tests. | Provider SDKs/native media and cancellation-resistant I/O require live soak/fault validation. SQL threads cannot be forcibly cancelled; transaction fences remain authoritative. |
| **V06 High — generated/queued/played conflation** | A turn completed after enqueue, before local playout. The runtime now distinguishes generation, synthesis, submission, enqueue, local playout and interruption; waits for `AudioSource.wait_for_playout`; keeps queued turns interruptible. Interrupted generated exchanges use `interrupted` message status and do not become completed business receipts/history. | `test_reliability_boundaries.py:76`, `:104`; `test_voice_ownership.py:182`; `tests/reliability/test_worker_pipeline.py` tests normal and interrupted SQL persistence. | Local playout completion does **not** prove browser playback or human hearing. No client playback acknowledgement or word-level heard alignment exists. |
| **V07 High — RMS VAD/echo susceptibility** | Energy onset immediately caused barge-in. Listening still accepts 40 ms onset; during queued output a separate 120 ms sustained-activity confirmation rejects brief noise while retaining onset audio. Utterance IDs prevent an old endpoint from ending a new input. | Deterministic short/quiet/noise/activity and stale-end tests in `test_reliability_boundaries.py`; native capture lifecycle tests. | **PARTIAL.** This is not speech-aware or semantic VAD, echo classification, backchannel handling or false-interruption resumption. Sustained laptop-speaker echo can still trigger it. No claim that the historical echo suspicion is proven or solved. Physical labelled testing is required before further tuning. |
| **V08 High — browser recovery** | Missing device/track/playback event handling and recovery controls. Device failure/unpublication/ended tracks release capture and room ownership; bounded retry is explicit. Autoplay has a user-gesture recovery button. Late token/audio callbacks and stale notices are fenced. | Actual component handler tests in `apps/dashboard/app/lib/voice-session.test.mjs`, with deterministic hooks/SDK/media. | These are offline component tests, **not** Chrome/Edge permission, device removal, WebRTC or acoustic acceptance. No device selection UI was added. |
| **V09 High — startup/recovery outcomes** | Bridge startup failure returned normally; no pending expiry or replacement grace. Startup now propagates sanitized failure. Pending attempts expire after 45 seconds; browser replacement grace is 10 seconds, SDK reconnect deadline 30 seconds. Sequence/generation fences reject stale notices. | Connect-failure regression, persisted-expiry/failure SQL tests, browser replacement/network tests. | Production supervision and real network/process-replacement campaigns remain unverified. Old worker exit cause is unknown; new exit diagnostics cannot retroactively establish it. |
| **V10 Medium — serialized speech latency** | Full STT finalization and validated/tool-grounded answer precede TTS. This semantic boundary is retained; a 120-second monotonic turn budget contains bounded stage deadlines. First TTS audio and endpoint-to-submission timings are recorded. A healthy AssemblyAI stream is reused across turns in one runtime; reconnects consume the shared new-start budget. | Existing STT/LLM/tool/RAG/deadline regressions; worker pipeline exercised with synthetic providers. | **PARTIAL.** No incremental LLM-to-speech or native speech-to-speech migration. No measured evidence yet justifies changing grounded-answer release. Offline lifecycle metrics cannot confirm vendor-side capacity or remote closure; live latency and reliability remain unverified. |
| **V11 Medium — resource bounds/cost** | Unbounded native input/default one-second output queue and per-frame SQL checks. Native input is 50 frames; output queue is 200 ms; resources close explicitly. Transcript callback queue is bounded. Audio-only authority grants last at most 100 ms and never extend past verification-start/lease expiry. Worker watch SQL runs outside the event loop. | Queue overflow, stream/source cleanup, grant expiry/slow-check/cancellation tests; real worker SQL verification path. | A grant introduces at most its bounded interval before detecting ownership loss; business/tool writes retain full transactional fences and do not use the cache. Queue duration/capacity under real scheduling/load is unmeasured. Some startup/bootstrap DB work remains synchronous. |
| **V12 High — inaccurate/opaque diagnostics** | Logger dropped useful fields; stage-prefixed codes became generic UI errors; handled failures looked successful. Expanded sanitized envelopes/log fields, handled-error/cancellation observations, fixed histograms, route-template tracing and startup-presence booleans were added. SDK bodies/access URLs/exception messages are excluded. | `tests/unit/api/test_voice_diagnostics.py`; enclosing-turn/LLM error tests; existing STT/TTS failure observations. | Worker metrics are process-local, not automatically aggregated into API metrics. No fleet dashboard, live p95 distribution or operational reconciliation UI was built. Generic unexpected errors remain conservative. |
| **V13 Medium — ambiguous uncertainty** | Running receipts were created before a transcript. Voice receipts are now admitted after finalized input, use reserved `voice:` keys, and are reconciled conservatively on assignment replacement. Generated audio delivery is independent of tool/claim truth. Text keys cannot spoof the reserved prefix. | `test_voice_ownership.py:182`, `:216`; normal/interrupted worker tests; HTTP idempotency and existing claim receipt tests. | Existing historical receipts were not rewritten. No automatic replay or repair of uncertain business actions; no new operator reconciliation screen. |
| **V14 Medium — voice provenance/text quality** | Process pace was outside version hash; structured content could be spoken. Effective public speech profile and digest are now observed, exact synthesis text is persisted separately, structured JSON/code is not read as conversational speech, long text prefers sentence boundaries. Published config is preserved. | Sarvam/registry profile, pacing/segmentation tests; speech/display/persistence tests. | Listening naturalness, persona suitability and number/code pronunciation remain unverified. No undocumented prosody controls, voice change, audition or paid synthesis was introduced. |

Important implementation anchors:

- `apps/api/src/xymphony_api/services.py:502` — idempotent session creation;
  `:737` — scoped stop; `:799` — exclusive voice preparation.
- `apps/api/src/xymphony_api/routes/sessions.py:169` — voice token admission;
  `apps/api/src/xymphony_api/voice_policy.py:8` — common policy/attempt parsing.
- `apps/api/src/xymphony_api/persistence/scoped.py:117` — expected-room fence.
- `packages/agent-runtime/src/xymphony_runtime/runtime.py:534` — supervised turn;
  `:1248` — immediate cancellation; `:2497` — interrupted exchange persistence.
- `packages/agent-runtime/src/xymphony_runtime/audio_grant.py:7` — bounded media grant.
- `packages/realtime/src/xymphony_realtime/livekit_transport.py:69` — participant
  admission; `:219` — 200 ms queue; `:243` — playout; `:334` — bounded native input.
- `packages/providers/src/xymphony_providers/sarvam_tts.py:70` — effective profile.

## C. Architecture and Person 2 handoff

PostgreSQL remains the single authority. No Redis, new schema, migration,
provider, persistent STT architecture or autonomous-agent layer was introduced.
The fast media path invalidates playback promptly; the deep path retains the
existing authorized tools, revisions, receipts and grounded answer boundary.

Shared interfaces requiring coordinated rollout:

1. `POST /sessions` accepts optional `client_request_id: UUID`. Same scoped actor,
   project and operation reuse a session; a conflicting explicit config fails.
   Existing callers without the field retain existing semantics.
2. `POST /sessions/{id}/voice-token` accepts optional `{connection_id: UUID}`.
   Browser clients should supply/reuse it for uncertain admission retries.
   The token response shape is unchanged; room format now carries attempt and
   database-clock creation time. New rooms yield deterministic browser identity.
3. `POST /sessions/{id}/voice-stop` accepts `{room_name: string}`. A stale room
   cannot pause the current owner. The existing administrative `/stop` remains.
4. Public session creation rejects non-null `livekit_room` with
   `422 / room_server_owned`; internal telephony service composition is retained.
   A second browser gets `409 / voice_connection_owned`; expired same-attempt
   retries get `409 / voice_connection_expired` and must create a new operation.
5. Voice-disabled admission preserves `503 / livekit_not_configured` for existing
   consumers, but distinguishes disabled safety profile from missing transport
   in message/details. HTTP health alone is not voice eligibility.
6. Event fields are additive: error stage/category/provider, TTS final marker,
   input utterance ID. Client notices carry assignment generation/sequence.
7. Voice receipt keys reserve `voice:`. HTTP text callers must not use that prefix.
   Replacement reconciles only those reserved receipts, never unrelated text
   receipts or uncertain tool operations.
8. Interrupted messages use the existing `interrupted` status with delivery
   metadata; Playground/Sessions show a warning. Complete committed history stays
   distinct. No evidence that generation equals hearing is introduced.
9. Scoped lifecycle repositories accept `expected_room`. Cleanup persistence is
   separately assignment-fenced, cannot complete business receipts, and cannot
   pause a newer room. Business/tool authorization is unchanged.

Deploy API, worker and dashboard coherently. Drain old active browser rooms before
rollout; legacy room names do not establish the new attempt-owner identity.
Do not weaken existing claim, tool, project, handoff or provider admission fences.
There is no feature flag for rolling only half this protocol back. A rollback
requires restoring the coherent application checkpoint after draining rooms;
it does not require reverting database schema.

## D. Files changed and preservation

The manifest at the end lists all changed/new files. The six starting files are
the Sarvam adapter/registry, their two test modules, `test_session_voice_gate.py`
and `docs/sarvam-tts.md`. Their existing changes were retained, including the
validated optional `SARVAM_TTS_PACE` override and long-text segmentation.

No `.env`, lockfile, package manifest, migration or Compose edits. No normal
development DB operations or manual acceptance business-record changes. Both
published voice versions and existing session/claim bindings were preserved.
Worker registration/heartbeat rows changed through normal startup; authorized
live turns appended messages, receipts, observations and a claim proposal
operation through the application. The claim form remained revision 7.

## E. Validation results

| Check | Result / boundary |
|---|---|
| Initial focused Python baseline | 635 passed before reliability changes. |
| Final unit + rollback-only acceptance | 1,123 passed; 12 deprecation warnings. |
| Independent-transaction PostgreSQL reliability tests | 18 passed; one existing deprecation warning. |
| Dashboard library/component handler tests | 72 passed, including 13 new offline VoiceSession lifecycle cases. |
| TypeScript | `npx tsc --noEmit --incremental false` passed. |
| ESLint | No errors; one pre-existing effect warning at `app/agents/[id]/voice/page.tsx:88`. |
| Production dashboard build | Webpack succeeded, including TypeScript and 19 static pages; isolated copy outside OneDrive. |
| Mypy | 236 source files passed. |
| Scoped Ruff and `git diff --check` | Passed. |
| Browser | Unauthenticated login page inspected automatically. Human Chrome/Edge voice test: clear audio reported, unintended interruption and pronunciation failure reported, later provider-busy error. Full voice acceptance FAILED. |

Counts overlap; do not add focused/subsequent runs together. Intermediate failures
were corrected: cancellation/bridge expectations changed, direct fake playout
tests did not submit any audio, strict retry semantics required explicit
expectations, nullable clock reads failed Mypy, and two long lines failed Ruff.
The first temporary production build lacked a repository-relative shared JSON
file; preserving monorepo layout corrected that staging failure. No dependency
installation or in-place `.next` deletion was used.

### Database safety

Ordinary `tests/integration` fixtures create/migrate `xymphony_test` and truncate
tables, so that suite was not run directly. A new, previously absent DB,
`xymphony_test_voice_reliability_20261022_155346`, was created on local Docker
5433 and migrated using only the existing chain to `0037_claim_handoffs`.
This happened only in that new isolated DB, not acceptance/development.

`tests/reliability/conftest.py` requires the explicit isolated URL, checks its
local host/port/name/revision, and never creates/migrates/truncates/deletes. It
uses unique synthetic rows and retains them for inspection. The DB is retained.
`tests/acceptance` uses an outer rollback/nested savepoints in the dedicated
acceptance DB; it does not retain test claims or truncate existing records.

Reproduction from the repository root, using installed dependencies:

```powershell
.venv\Scripts\python.exe -B -m pytest tests/unit tests/acceptance -q --tb=short
.venv\Scripts\python.exe -B -m mypy --no-incremental
```

```powershell
@'
import os
import pytest
from dotenv import dotenv_values
from sqlalchemy.engine import make_url
u = make_url(dotenv_values('.env')['DATABASE_URL'])
assert u.host in {'localhost', '127.0.0.1'} and u.port == 5433
os.environ['VOICE_RELIABILITY_TEST_DATABASE_URL'] = u.set(
    database='xymphony_test_voice_reliability_20261022_155346'
).render_as_string(hide_password=False)
raise SystemExit(pytest.main(['tests/reliability', '-q', '--tb=short']))
'@ | .venv\Scripts\python.exe -B -
```

The URL is never printed. Do not redirect the isolated tests to another database.

In `apps/dashboard`:

```powershell
node --test app/lib/*.test.mjs
npx tsc --noEmit --incremental false
npm run lint
```

## F. Performance and voice measurements

| Measurement | Evidence |
|---|---|
| p50/p95/p99 connection readiness | NOT MEASURED. |
| Endpoint to first audible speech | NOT MEASURED; server endpoint-to-submission timing is instrumented, not equivalent to audible latency. |
| Audible interruption p95/p99 | NOT MEASURED; deterministic tests prove local clear precedes blocked DB settlement. |
| False/missed interruption rates | NOT MEASURED; synthetic RMS tests are not acoustic classification evidence. |
| Naturalness / clarity / expression score | NOT MEASURED; no listening campaign. |
| Availability / preventable-failure SLO | NOT MEASURED; passing regressions do not establish 99.5% availability. |
| Load / real provider capacity | NOT MEASURED; no quota probe or repeated paid attempts. |

Configured bounds: native input 50 frames at requested 16 kHz mono; output source
200 ms; audio ownership grant at most 100 ms; turn deadline 120 s; STT stage 60 s,
STT finalization 15 s, LLM 60 s, TTS 45 s. Stage budgets are contained by the turn
deadline and do not sum into an unbounded pipeline. Startup 60 s, microphone
permission 30 s, token request 15 s, replacement grace 10 s, SDK reconnect 30 s.
These are limits, not latency results.

### Live sample — not percentiles or SLO evidence

Four `agent.turn` summaries were persisted in the controlled test window:

| Turn prefix | Result | Endpoint → first server audio submission | TTS first audio | Total pipeline |
|---|---|---|---|---|
| `66cb66c8` | `ok`, local playout complete | 7,583 ms | 1,379 ms | 19,763 ms |
| `a8f413f7` | cancelled; human says interruption was unintentional | 2,891 ms | 1,043 ms | 7,469 ms |
| `1d0ebbe0` | `ok`, local playout complete; claim tool roundtrip | 3,997 ms | 1,022 ms | 9,675 ms |
| `ab03ebba` | error, normalized LLM `rate_limit`; no synthesis | none | none | 249 ms |

The local interruption listener/clear call measured 0.406 ms. That is only a
server function duration, not confirmation-to-speaker silence. These are tiny
individual samples, with different turn types, not p50/p95/p99 results. Server
submission is not first audible playback. The first response is clearly not
evidence of meeting the proposed short-turn latency target.

The human used **laptop speakers**, reported clear audio, said the interruption
was **not intentional**, and heard “vehicle” pronounced incorrectly. Correct
spelling `vehicle` is present in the persisted synthesis text for the first
completed reply. The effective observed profile was `bulbul:v4-flash`,
`simran_en_customer`, pace `0.95`, digest
`657f4632e320781fab2e72de9f9061e2a5c37c7711901d07140dad293c4ca77f`.
This points toward TTS pronunciation/voice behavior rather than an LLM spelling
error; without retained audio it does not establish the precise phonetic defect.

Sarvam's [HTTP stream reference](https://docs.sarvam.ai/api-reference/text-to-speech/convert-stream)
supports a `dict_id` for v4, and its
[pronunciation dictionary guide](https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/pronunciation-dictionary)
describes language-specific substitutions. The current repository adapter does
not forward `dict_id`; this is a possible scoped follow-up, not an existing
dashboard capability. No dictionary was created/uploaded and no phonetic spelling
hack, new persona or paid audition was introduced.

No voice was auditioned or replaced. The effective Sarvam profile can be compared
later using identical synthetic text; model-specific unsupported pitch/loudness
controls must not be invented. See `docs/sarvam-tts.md` for the existing official
reference links and scope of pace override.

## G. Operational readiness and current setup

Verified after safe restart, approximately **20:11 UTC / 23:11 Asia/Riyadh**:

| Service | Action / evidence |
|---|---|
| Docker `xymphony-postgres` | Reused; local 5433 accessible; acceptance revision `0037_claim_handoffs`, 85 public tables. |
| API | Old PID 36396 shut down through its existing terminal; safe launcher started PID 32124. `/v1/health` and `/v1/ready`: HTTP 200. |
| Dashboard | Reused PID 40836 on 3000; `/login`: HTTP 200; source updates use development HMR. |
| Voice dispatcher | Previously absent; safe launcher started PID 42884. Database registration active, lease valid; health command exit 0. |
| Background worker | Previously absent; safe launcher started PID 42368. Registration active, lease valid; health command exit 0. |

PIDs are a timestamped snapshot, not durable service identifiers. The wrapper
Python processes are parent/child launchers, not duplicate session workers.
Logs are private local files under `%TEMP%\xymphony-reliability-20261022-safe-*`.
Startup booleans independently show API/voice `voice_enabled=false`,
`livekit_configured=true`, `sarvam_key_present=true`. Completeness is not provider
authentication. The safe launcher forces all seven external-action gates false.

The prior workers' absent PIDs/expired leases were preserved as audit evidence.
Their historical exit cause remains unknown. New atomic health state retains
sanitized stop reason/time and cannot be overwritten by an older process. This
improves future evidence; it does not provide a production process supervisor.

### Preserved synthetic session

- Agent `42c26413-fb60-4f4d-b01d-be50aed6190a`.
- Published v2 `6992a5d0-788d-4b21-837f-005fdca98206`.
- Runtime `0e0bcb7d-6d72-481c-afe4-4cba0b9b755b`: paused, no room/error.
- Project `cfd8a00b-43cb-4783-bbb5-c36c906cf609`.
- Claim `2f88062d-46b6-4ce5-83fe-d7479b9912f4`.
- Claim session `caae40f4-9c93-4014-81de-46cf422753c9`: pending, revision 1;
  correct runtime/project binding confirmed by read-only query.
- Published config hash matches runtime; Groq `openai/gpt-oss-20b`, AssemblyAI
  `universal-streaming`, Sarvam `bulbul:v4-flash`, `simran_en_customer`, `en-IN`.
- Version stores speed 1.0; authorized acceptance pace override remains 0.95
  when using the separately enabled operator profile. Version is not rewritten.

Before startup there were zero queued/running jobs and zero requested voice rooms.
No replacement session or rebinding was created. `.env` fingerprint is unchanged.

### Safe health commands

Run at repository root; no migrations or provider requests:

```powershell
.venv\Scripts\python.exe -B scripts/acceptance-20261019.py check
.venv\Scripts\python.exe -B scripts/acceptance-20261019.py health-voice
.venv\Scripts\python.exe -B scripts/acceptance-20261019.py health-background
(Invoke-WebRequest http://127.0.0.1:8000/v1/health).StatusCode
(Invoke-WebRequest http://127.0.0.1:8000/v1/ready).StatusCode
(Invoke-WebRequest http://localhost:3000/login).StatusCode
```

Healthy workers under the safe profile deliberately do not dispatch browser
voice. The operator-profile command was blocked by automatic approval review;
local enablement instructions were sent to the human, with six non-voice gates
explicitly false. No attempt to bypass that rejection was made.

### Operator-enabled controlled retest

The operator reported executing those commands. API PID **46232** and voice
dispatcher PID **42908** replaced the safe-profile processes; dashboard and
background worker were retained. Read-only process-environment inspection
printed only whitelisted gates, DB name, pace and credential-presence booleans:
both have `VOICE_ENABLED=true`, six non-voice gates false, acceptance DB selected,
LiveKit fields present, Sarvam key present, pace 0.95. No secret value was output.
Health/readiness/dashboard returned HTTP 200 and both worker probes exited 0.
The runtime remained paused/unassigned with the same matching published version
and claim binding. Local active provider slots/cooldowns and requested rooms
were zero. This does not establish vendor account capacity.

One greeting was initially requested from the human in Chrome/Edge. Four turns
were observed before Stop. After the rate-limit observation, the human was told
not to retry. The settled runtime was paused, had no room/error, retained its
binding and had zero active local slots/cooldowns.

Persistence independently confirms two committed user/assistant pairs and one
interrupted pair, each exactly once. Receipts are two completed and two uncertain
(the interrupted turn and failed LLM turn); no active receipt remains in this
sample. An uncertain answer receipt is not evidence of an uncertain claim write.
The `propose_claim_fields` tool result was successful and persisted in assistant
metadata; its `runtime_proposed` claim operation exists. Form revision stayed 7,
so this is not evidence of a new accepted location value or final confirmation.

The new `llm.provider`, `llm.call` and `agent.turn` error observations all preserve
`rate_limit` for Groq `openai/gpt-oss-20b`. The SQL summary does not retain the
underlying HTTP/vendor code or local-versus-remote admission origin. The manual
terminal's provider diagnostic was not captured before restoration. Therefore
this new result cannot by itself establish HTTP 429 or a particular vendor
quota. The earlier documented Groq `RateLimitError/rate_limit_exceeded` is
separate historical evidence. No further provider request was made to diagnose it.

### Restored safe final state

After Stop was verified, only API and voice dispatcher were replaced using the
default acceptance launcher. Voice PID **9672** and background PID **42368** pass
their health probes (exit 0). API health/readiness and dashboard login return
HTTP 200. Startup booleans again independently confirm API/voice
`voice_enabled=false`, LiveKit configured and Sarvam key present. Six other gates
are forced false by the safe launcher. Logs are under
`%TEMP%\xymphony-reliability-20261022-restored-*`. Dashboard/PostgreSQL/background
were retained. No replacement session, manual claim write or provider probe was
performed during restoration.

## H. Remaining blockers and exact next acceptance

1. **Confirmed acoustic failure:** the 120 ms output-time activity confirmation
   did not prevent an unintended interruption on laptop speakers. Keep voice off.
   On the next separately bounded test, inspect actual browser capture settings
   and compare headphones/speakers after provider capacity is reviewed. Echo is
   plausible, not proven; no raw audio was captured or uploaded for diagnosis.
2. **Provider capacity:** historical Groq rate limit and AssemblyAI concurrency
   rejection remain separate external constraints. No new request established
   present quota. On a new rejection, stop once and retain sanitized evidence;
   do not change quota, cooldown, model or providers automatically.
3. **Further controlled human tests:** after capacity/acoustic planning, use one
   Chrome/Edge tab, existing account/session;
   refresh after dashboard changes. Start Voice only after readiness is confirmed.
   Say “Hello, introduce yourself briefly.” Stay quiet during its reply. Confirm
   actual audible clarity, reply completion and return to Listening. Stop at the
   first error, report its exact text, then Stop voice.
4. If that succeeds, test the authorized synthetic location and continuity:
   “The incident happened at Synthetic Orchard Road.” Then “What location did I
   just give you?” Verify actual tool invocation, claim revision and persistence;
   a correct-looking answer alone does not establish a committed claim update.
5. Separately test headphones versus laptop speakers, short phrases, intentional
   interruption, brief noise, long/mid-sentence pauses and repeated turns.
   Label false/missed events. Do not infer acoustic success from RMS fixtures.
6. Run real browser permission denial, device removal, autoplay and brief network
   loss, one fault at a time. Keep uncertain tool outcomes out of automatic replay.
7. Run isolated worker loss/lease expiry and business-write interruption cases
   before deployment; avoid fault injection against the preserved claim session.
8. Collect meaningful samples for latency percentiles and listening scores.
   Choose speech-aware VAD/session STT/incremental speech changes only from that
   evidence and explicit dependency review. Do not add a speculative architecture.
9. After Stop, verify no room/active provider slots and restore API/voice to the
   default safe launcher. Do not claim that local slots measure vendor capacity.

Test URL (not a credential):
`http://localhost:3000/agents/42c26413-fb60-4f4d-b01d-be50aed6190a/playground?session=0e0bcb7d-6d72-481c-afe4-4cba0b9b755b`

## I. Git checkpoint

- Branch `main`; HEAD `d4670d8559d851775c77f07815217d09274a6f81` unchanged.
- Work remains uncommitted and untracked; nothing staged, committed or pushed.
- Cached upstream was the same HEAD; remote synchronization was not checked.
- No secrets/dependencies/migrations/config files are intended for publication.
- Coordinate the shared contracts in section C before a coherent checkpoint.
  Do not publish this as production-ready or imply completed claims acceptance.

## J. Final verdict

**Not ready for acceptance.** Correctness regressions cover the
new protocol and media lifecycle, including actual PostgreSQL transactions and
the actual worker/bootstrap path with synthetic providers. The real browser test
produced clear audible output, completed/interrupted persistence and a successful
claim-tool roundtrip, but **failed smooth-interaction acceptance**: an unintended
interruption, pronunciation complaint and later LLM rate limit remain. Physical
device/network recovery, echo robustness, audible interruption timing,
naturalness, sustained provider capacity, load/SLOs and full M1–M10 acceptance
are not established. All live gates have been returned to safe/off.

Do not describe the system as production-ready or equivalent to GPT-Live.

## Changed-file manifest

Generated from the scoped working-tree checkpoint below; includes preserved
pre-existing files. No files are staged or committed by this manifest.

- `apps/api/src/xymphony_api/logging.py`
- `apps/api/src/xymphony_api/main.py`
- `apps/api/src/xymphony_api/metrics_state.py`
- `apps/api/src/xymphony_api/persistence/scoped.py`
- `apps/api/src/xymphony_api/provider_admission.py`
- `apps/api/src/xymphony_api/routes/sessions.py`
- `apps/api/src/xymphony_api/schemas.py`
- `apps/api/src/xymphony_api/services.py`
- `apps/api/src/xymphony_api/text_turn.py`
- `apps/api/src/xymphony_api/turn_receipts.py`
- `apps/api/src/xymphony_api/voice_policy.py`
- `apps/api/src/xymphony_api/worker_coordination.py`
- `apps/dashboard/app/agents/[id]/playground/page.tsx`
- `apps/dashboard/app/components/voice-session.tsx`
- `apps/dashboard/app/lib/api.ts`
- `apps/dashboard/app/lib/voice-session.test.mjs`
- `apps/dashboard/app/sessions/page.tsx`
- `apps/runtime-worker/src/xymphony_runtime_worker/background.py`
- `apps/runtime-worker/src/xymphony_runtime_worker/bootstrap.py`
- `apps/runtime-worker/src/xymphony_runtime_worker/health.py`
- `apps/runtime-worker/src/xymphony_runtime_worker/main.py`
- `docs/manual-acceptance/claims-readiness-20261019.md`
- `docs/manual-acceptance/voice-reliability-20261022.md`
- `docs/sarvam-tts.md`
- `packages/agent-runtime/src/xymphony_runtime/audio_grant.py`
- `packages/agent-runtime/src/xymphony_runtime/bridge.py`
- `packages/agent-runtime/src/xymphony_runtime/dispatch.py`
- `packages/agent-runtime/src/xymphony_runtime/observability.py`
- `packages/agent-runtime/src/xymphony_runtime/response_text.py`
- `packages/agent-runtime/src/xymphony_runtime/runtime.py`
- `packages/contracts/src/xymphony_contracts/events.py`
- `packages/contracts/src/xymphony_contracts/media_transport.py`
- `packages/providers/src/xymphony_providers/assemblyai_stt.py`
- `packages/providers/src/xymphony_providers/registry.py`
- `packages/providers/src/xymphony_providers/sarvam_tts.py`
- `packages/realtime/src/xymphony_realtime/activity_detector.py`
- `packages/realtime/src/xymphony_realtime/livekit_transport.py`
- `tests/acceptance/test_claims_browser_voice.py`
- `tests/acceptance/test_claims_review_checkpoint.py`
- `tests/reliability/conftest.py`
- `tests/reliability/test_voice_http.py`
- `tests/reliability/test_voice_ownership.py`
- `tests/reliability/test_worker_pipeline.py`
- `tests/unit/api/test_session_voice_gate.py`
- `tests/unit/api/test_voice_diagnostics.py`
- `tests/unit/api/test_voice_policy.py`
- `tests/unit/providers/test_admission_cancellation.py`
- `tests/unit/providers/test_sarvam_tts.py`
- `tests/unit/providers/test_tts_registry.py`
- `tests/unit/realtime/test_voice_capture_lifecycle.py`
- `tests/unit/runtime/test_reliability_boundaries.py`
- `tests/unit/runtime/test_runtime_media_bridge.py`
- `tests/unit/runtime/test_voice_recovery.py`
