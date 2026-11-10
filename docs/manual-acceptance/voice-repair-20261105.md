# Voice repair evidence — 5 November 2026

Worktree: `voice-claim-acceptance`, detached HEAD
`ac97b37c66188424d966409fcee4769d8acc2c40`. No commit or push.

## Confirmed defects and repairs

* Groq streams with no usable answer could end successfully at the adapter boundary,
  producing a generic runtime `llm_provider` failure. Empty/whitespace, missing terminal
  markers and output-budget truncation now fail explicitly, without dispatching partial
  tools, committing a phantom answer, speaking reasoning, or automatically retrying.
* Valid configured GPT-OSS reasoning effort was not forwarded. The adapter now validates
  and forwards it. Successful and failed stream summaries include finish reason, usage
  where supplied, output/reasoning character counts and effective budget/effort. No
  reasoning text, answer text, argument values, credentials or tokens are logged.
* Durable failed turn receipts previously collapsed known causes into
  `interrupted_execution`. Specific runtime failure codes now survive while receipts
  retain uncertain/no-automatic-replay semantics after provider dispatch.
* The local fixture tried to prepare a new intake owner while an older authorized owner
  remained valid. Recovery is now explicitly opt-in for this synthetic harness only:
  the normal staff revocation service revokes the previous grant only after confirming
  a paused, roomless, unleased runtime. Normal customer ownership checks are unchanged.
* Real browser testing found that fresh-turn AI proposals could overwrite an already
  saved manual correction. Revision checks only covered concurrent edits. Existing
  immutable operation provenance now protects current manual corrections/reviews,
  including dependent fields, while unrelated valid proposals can still commit.

The historical empty response's finish reason/usage was not retained; reasoning-budget
exhaustion is NOT established as its historical cause. Groq documents that GPT-OSS
supports low/medium/high reasoning effort and that completion budgets include reasoning:
https://console.groq.com/docs/reasoning and https://console.groq.com/docs/api-reference.

## Actual browser acceptance with provider doubles

`node tests/manual/claims_browser_e2e.mjs --reuse-dashboard` passed against the actual
Next customer interface on localhost:3002, API on localhost:8002, local LiveKit on
127.0.0.1:7880 and a retained PostgreSQL copy. Only vendor STT/LLM/TTS boundaries were
doubled. The production runtime, tools, claim adapter, SQL persistence, SSE, browser
microphone capture from a controlled WAV, WebRTC and browser audio element were used.

Clean isolated database: `xymphony_test_claims_browser_d44e9e971804`.
Original claim UUID/reference/tenant were preserved in the copy. No original claim
fields or original conversation messages were changed by this simulation.

Passed:

1. Fresh single-use grant exchange and correct customer claim.
2. Browser capture, local LiveKit transport and final STT adapter event.
3. Three complete turns; fragmented sequential tool calls and strict argument parsing.
4. Incident date/description/location proposals, awaited confirmation (not fabricated
   confirmation), follow-up handling and a spoken bumper correction.
5. A manually saved location surviving a subsequent conflicting AI proposal.
6. Real SQL persistence and live form refreshes; original two messages plus six new
   messages in the copy, form revision 6. Missing policy information remained missing.
7. Sarvam PCM decoding and real LiveKit output delivery. Chrome reported a playing
   audio element, 73,125 inbound audio bytes and positive decoded audio energy
   (0.11549496577361758). This is NOT a claim of human/physical speaker audibility.
8. End conversation, review, reload persistence, desktop/mobile overflow checks.
9. Zero failed customer HTTP requests, no claim submission, clean worker shutdown,
   no live assignment lease remaining in either source or test copy.

Artifacts remain ignored under `.venv/acceptance-evidence/`: `offline-worker-clean-run.log`,
`offline-claims-1280.png`, `offline-claims-390.png`, plus prior failed-run evidence.
The separate `--access-only` Chrome check also passed against the original acceptance
database, without creating an RTCPeerConnection or requesting a microphone.

## Checks

* Backend unit tests: 1,182 passed.
* Complete `tests/integration/claims` suite: 239 passed, using separately created,
  retained isolated databases. No migration was applied to the original acceptance DB.
  After the final fresh-owner recovery adjustment, the complete browser-intake lifecycle
  suite passed 13/13, including active-session pinning and fresh-owner version cutover.
* Frontend `node --test app/lib/*.test.mjs`: 94 passed.
* TypeScript: passed (`npm exec tsc -- --noEmit --incremental false`).
* ESLint: zero errors, one existing agent voice-page effect warning.
* Production `npm run build -- --webpack`: passed.
* Relevant Ruff checks, Node browser-runner syntax and `git diff --check`: passed.

The browser harness uses a new state filename via `XYMPHONY_OFFLINE_STATE` for each
fresh copy; it refuses to overwrite prior state/dumps. `XYMPHONY_OFFLINE_REUSE_DASHBOARD=1`
reuses the existing dashboard/API port instead of starting a second dashboard.
Original API services must be restored after this explicit offline cutover.

## Remaining live boundary

No live voice/inference/STT/TTS requests, SMS or insurer submission occurred during
this repair. After explicit approval, exactly one authenticated Groq model-list request
succeeded through the normal publication helper. Its validation receipt is durable and
the updated local version was published. No additional availability request was made.

The original acceptance claim remains form revision 2, with its original two messages
and no live voice lease. Published local version `d8fb1e2b-8610-4970-93d3-4bc38d81cb93`
preserves the same agent/model and other settings, using 4,096 completion tokens and low
reasoning effort. Effective bootstrap configuration was verified, not only the saved JSON.
Existing published versions were not edited or silently repinned.

Safe paused-version cutover now creates a new immutable runtime after ending the old
attempt through normal lifecycle operations. Active rooms, live leases, wrong tenant,
wrong agent and unpublished configurations cannot be migrated. Recovery and new binding
receipts have separate idempotency keys and ordered creation times, preventing the
fresh-grant + version-change unique-key collision reproduced against the acceptance DB.
Customer history remains claim/project/organization scoped across these attempts.

Prepared intake: `3122b845-b19d-4fc7-8606-e4c7ad2ee84c`.
Prepared runtime: `3d6d445e-4629-5ee9-95c2-c49d17f2496c`, paused, roomless and unleased.
Original runtime `5ae00bd5-4d44-5ac3-b1bb-0e605c378c27` and its two messages are retained.
Actual Chrome access/review/reload passed after the new-version cutover, without audio.

The fresh five-minute guard is armed and unused; its timer begins only with the user's
voice-start request. The 270-second cutoff leaves cleanup margin before five minutes.
No microphone, room or live provider session was automatically started.

Verdict: READY FOR ONE CONTROLLED LIVE TEST, not FULLY VERIFIED. Physical audibility and
actual provider-driven extraction/correction remain for the user-initiated test.
Open http://localhost:8002/browser-fixture, create a fresh isolated customer link, open
the claim, verify `CLM-0B0827DEFFDA4303B17953206128CDC0`, then start voice once.
The fixture issues the fresh grant on the deliberate button click; tokens are not logged.

## Execution-policy event

Starting a separate production dashboard on 127.0.0.1:3012 was rejected twice by automatic
approval review, including after explicit user approval; no reason beyond "blocked by
policy" was supplied. That process was not started. Browser tests instead safely reused
the existing dashboard with an isolated API/database, then restored the original API.

## Files changed during this repair

Application implementation:

* `packages/providers/src/xymphony_providers/groq_llm.py`
* `packages/agent-runtime/src/xymphony_runtime/runtime.py`
* `packages/agent-runtime/src/xymphony_runtime/turn_boundary.py`
* `apps/api/src/xymphony_api/logging.py`
* `apps/api/src/xymphony_api/turn_receipts.py`
* `apps/api/src/xymphony_api/claims/service.py`
* `apps/api/src/xymphony_api/claims/intake.py`
* `apps/api/src/xymphony_api/routes/customer_claims.py`
* `apps/dashboard/app/components/voice-session.tsx`

Regression tests and isolated acceptance tooling:

* `apps/dashboard/app/lib/voice-session.test.mjs`
* `tests/unit/providers/test_groq_llm.py`
* `tests/integration/claims/test_runtime.py`
* `tests/integration/claims/test_speech_handoff.py`
* `tests/integration/claims/test_browser_intake.py`
* `tests/integration/claims/test_acceptance_draft.py`
* `tests/manual/acceptance_voice_draft.py`
* `tests/manual/approved_voice_fixture.py`
* `tests/manual/fresh_customer_fixture.py`
* `tests/manual/offline_voice_browser.py` (new)
* `tests/manual/claims_browser_e2e.mjs` (new)
* This evidence report (new).

Earlier unrelated work remains present. No dependency manifests, lockfiles, migration
files or environment files were edited. Four recovery stashes are unchanged.

## Offline lifecycle follow-up — 2026-11-05

The recorded attempt finalized speech, completed Groq tool execution and submitted initial synthesized audio. A pause was persisted while a subsequent transcript was completing; the revoked execution fence was then reported as a fatal worker failure and the approval watchdog closed. The trace does not establish completed browser playback or audibility.

The current repair classifies normal execution withdrawal separately from provider failure, stops late bridge input, preserves the approval deadline, scopes watchdog failure events to the current attempt and retains the first closure reason. Offline tests cover final transcript after pause, deadline and closure behavior, customer origin/CSRF/context checks at the approval gate, and a paused worker with a valid lease. These tests do not prove real-provider playback or a complete customer conversation. The consumed approval window must not be reused. A fresh authorized attempt and a human audibility check remain necessary.

The dashboard build imports the shared Sarvam voice catalog from the contracts workspace. Turbopack is configured with the workspace root so that the existing catalog remains accessible without duplication.

Validation follow-up: the workspace-root Turbopack setting restored the shared catalog import; production build and separate TypeScript check passed. Offline checks: 1,185 Python unit tests, 240 isolated claims integration tests (including approval gate and paused lease), and 95 dashboard tests passed. No real-provider attempt or browser audibility check was performed. The acceptance claim retains the expected reference and the published version is d8fb1e2b-8610-4970-93d3-4bc38d81cb93; that version belongs to agent c0e62c91-df97-4a8d-9dda-f7010fcb05a0. The separately specified dba99197-eef4-4aa7-be74-089249f29006 is absent from both agent and version tables in the acceptance database and requires clarification before preparing the next attempt. The old runtime is paused with no room or active lease.

## Explicit continuous acceptance mode (implementation not activated)

The ordinary application worker has no fixed conversation-duration limit in its serve loop. Its 15-second execution leases renew on five-second heartbeats; 120 seconds is the no-participant idle timer. In contrast, approved_voice_fixture deliberately stops paid execution after 270 seconds and terminates its own worker after 295 seconds, implementing the earlier five-minute authorization. Customer grants and customer sessions independently default to 3,600 seconds; a session expires no later than its grant. A consumed grant cannot be exchanged again. Customer SSE streams default to 300 seconds and reconnect independently of authentication. Voice participant tokens are minted with a 600-second TTL; this is token admission lifetime, not evidence of a room conversation deadline. Provider and per-turn deadlines are separate operation bounds.

A future fresh local campaign may explicitly select `until_stopped: true` only when both fixture and worker are launched with `XYMPHONY_ACCEPTANCE_UNTIL_STOPPED=1`. This mode refuses production and any database/claim outside the designated isolated acceptance pair. It removes only the harness's fixed execution/hard-stop deadline; heartbeat loss, invalid scope, authorization revocation, terminal intake, unexpected concurrent sessions and fatal failures remain fail-closed. The default bounded campaign and production application are unchanged. Never retrofit this flag into a consumed campaign. This change has NOT been activated in the current campaign and does not authorize external traffic.

Regression verification: 15 approval-window tests passed, including simulated elapsed time beyond fifteen minutes, explicit closure, default bounded behavior, absent opt-in, production refusal and incorrect claim/database refusal. These are clock/state tests, NOT a fifteen-minute voice acceptance run. Access renewal/development-only direct identity, actual room/token reconnect behavior and sequential-session browser acceptance remain outstanding. No production lease is resurrected after expiry: reacquisition must retain generation fencing.

### Authentication boundary diagnostics

AppError logs now include the matched route template, method and a Boolean indicating customer-session-cookie presence. Raw paths, query strings, cookies and tokens are not logged. A regression test exercises an actual failing FastAPI request with synthetic secret material and proves the formatted diagnostic excludes that material. The earlier 401 records cannot be retrospectively assigned to a Resume request because they lacked this metadata. This instrumentation does not establish or repair the reported authentication root cause, and the existing API process must load the new code before it can produce these diagnostics.

## Consolidated repair continuation — 2026-11-05

`tests/manual/direct_claim_access.py` provides an explicitly installed local entry at `/acceptance-customer`. The launcher installs it only with `XYMPHONY_ACCEPTANCE_DIRECT_ACCESS=1`. Production, non-loopback PostgreSQL, databases outside `xymphony_test_claims_*`, and mismatched configured claim/project/operator are refused. Browser input cannot select a claim. Ordinary customer routes do not fall back to this entry after 401. Same-origin entry produces strict customer cookies and retains normal CSRF/context checks for subsequent writes. The current schema requires a grant FK: an internal consumed authority row is created without a link token ever being exposed or exchanged. This is not a production passwordless login endpoint. The local customer lifetime is 24 hours; this is not indefinite active-session renewal. A live/leased prior intake cannot be taken over; explicit synthetic login may recover only a safely paused, unleased owner through the normal intake recovery path. The mode is not enabled in the previously running service.

A separate frontend defect was confirmed: receipt of TTSChunk set Speaking without browser playback readiness. TTS metadata now leaves the UI processing until a subscribed audio element can play and LiveKit reports worker audio activity. A regression checks both the negative (metadata only) and positive (playable active worker track) cases. This indicates browser media readiness/activity, not human audibility or complete acoustic playback. Completion continues to use the existing runtime event and remains subject to end-to-end acoustic acceptance.

The existing three-turn SQL/runtime/real-Sarvam-decoder integration now also exercises eight scripted speech turns, fragmented tools, persisted messages/receipts, revision progression and multiple corrections. SDK/HTTP endpoints are deterministic doubles; output audio is synthetic PCM, not real provider speech. This test cannot establish eight audible real-agent replies.

Ambient-noise limitation: local speech onset is energy/duration based, not a trained speech/echo classifier. Browser noise suppression/echo cancellation and transient rejection exist, but realistic microphone noise/quiet speech ground-truth fixtures and physical speaker/microphone observations are still required before claiming false-positive/false-negative or WER improvements. No unmeasured threshold change is described as a fix.

## Final continuation evidence — 2026-11-06

The saved aggregate run (`.venv/acceptance-evidence/offline-final-20261106.xml`) completed with 1,435 passed and one failure. The new eight-turn fixture opened mocked SDK connections almost instantly, reached the real five-starts/minute admission guard and timed out awaiting SDK construction. The conversational eight-turn case now uses a provider-local controlled clock representing twenty seconds between spoken answers; asyncio deadlines remain real and admission is not disabled or increased. The three-turn/eight-turn persistence cases plus atomic PostgreSQL start-limit check reran successfully: four passed (`speech-final-20261106.xml`). A separate regression asserts the sixth rapid start is denied before constructing an SDK client. These results do not assert that arbitrarily rapid real speech can never hit the configured connection-start budget.

The direct synthetic renewal implementation initially attempted to renew after `call_next`, which could conflict with a FastAPI yielded transaction still holding the same grant row. Renewal now commits before executing the normal route and is limited to process-local issued synthetic principals; normal authentication still rejects expired or revoked access. Direct-access integration tests reran: two passed (`direct-access-fixed-20261106.xml`). Successful active local requests renew both database expiry and cookie lifetimes; inactive expiry and explicit revocation are not revived. Restarting the harness loses its process-local issued-principal registry and requires explicit local entry again, not a customer link.

Services: the tested local API was restarted on loopback 8002 with direct access installed and voice disabled. `/v1/ready` and `/acceptance-customer` returned HTTP 200. The worker was launched with the continuous profile but remains unarmed/voice-disabled. Dashboard startup on loopback 3002 with CUSTOMER_API_BASE_URL=http://127.0.0.1:8002 was rejected by automatic execution policy with no further reason. No alternative startup mechanism was used to bypass that rejection. Therefore current browser acceptance cannot be claimed. No customer link was issued/exchanged and no approval marker was created in this continuation. No provider traffic was initiated.

Python mypy: no issues in 237 source files. Ruff passed. The preceding dashboard run passed build, separate TypeScript, 96 frontend tests and ESLint with one existing warning; no dashboard source changed in this continuation. Real laptop noise classification, acoustic playback completion, eight real-provider responses, a second full voice conversation, and the fifteen-minute real voice acceptance are still unverified. An energy/duration detector cannot be claimed to distinguish background conversation or all fan noise without representative audio/hardware validation. The recurring historical 401 request still lacks a captured failing request/cookie trace; the explicit local entry is an acceptance facility, not a demonstrated repair of that historical production-authentication failure.


## Comprehensive repair continuation — 2026-11-06 (in progress)

Production dashboard builds now require an explicit `NEXT_PUBLIC_API_BASE_URL`; both browser and customer-proxy targets must agree. Build with both targets set to `http://127.0.0.1:8002`. Runtime target changes incompatible with compiled authentication fail clearly instead of silently using a second API. The rebuilt static chunks contain the intended 8002 origin and no `localhost:8000` reference. Build and separate TypeScript passed before the final sequential-conversation UI change; final validation is pending.

Customer voice startup tests now invoke the actual throwing `claimResponse` parser. Typed failures retain approval reason/retryability and distinguish authentication, closed approval and transient failures. Autoplay recovery restores the current-generation playback-ready state. `WorkerAudioQueueDrained` is expressly local queue evidence. New scoped, one-use `BrowserPlaybackAcknowledged` packets report only an observed playing media element; no worker receipt or browser packet establishes human audibility or complete acoustic delivery.

AssemblyAI now reuses a session-scoped SDK connection across utterances. Eight sequential mocked utterances consume one connection admission. Actual reconnections retain the five-starts/minute budget. Focused provider/runtime checks: 68 passed; ordered diagnostics: 105 passed. VAD subtracts frame DC bias: synthetic false starts 4/8 to 1/8, AC surrogates missed 0/3. This does not solve sustained fan noise, background speech, echo classification, or establish physical microphone accuracy.

Synthetic access provenance and fixture signing authority are durable and DB scoped. Explicit re-entry after restart safely restores enrollment and missing CSRF; expired/revoked/wrong-tenant principals remain rejected. A new authorized, CSRF-protected `POST /v1/customer/claim/voice-new` explicitly appends a new intake after a completed and settled conversation. It retains old terminal guards, conversation history and form data; customer UI requires a separate action and does not start capture automatically. Its request receipt is retained after uncertain transport outcomes. Backend restart/access/sequential tests: 59 passed.

Scanner IPv4 healthcheck and harmless INSTREAM scan pass; previous scanner container/data retained. PostgreSQL loopback-only Compose mapping is prepared but not applied while SQL tests run. No Redis application dependency was found; no Redis service was invented.

Validation in progress: 102 dashboard tests passed before adding the sequential UI regression; the new sequential UI regression passed separately. Mypy passed 237 source files. ESLint has zero errors and one existing agent voice effect warning. Broad Ruff found four pre-existing import-order issues in migrations 0005–0008; migrations were not edited. Full Python test rerun has exposed claims integration SQL-connect failures; they are not a passing result and require diagnosis before readiness. Evidence lives under `.venv/acceptance-evidence/repair-*`.

Automatic execution review rejected the exact loopback dashboard startup with both correct API variables as blocked by policy. No alternate mechanism was used to bypass it. Browser acceptance, eight real-provider responses, sequential real conversations, fifteen-minute live operation and physical audio/noise measurements remain blocked/unverified. No provider call, new real customer grant, campaign arming, SMS or claim submission was performed.


### Verified final offline checkpoint — 2026-11-06

Fresh, uninterrupted run: **1,521 passed, 33 warnings**, `pytest tests/unit tests/integration/claims -q --tb=short -o faulthandler_timeout=45` through the established private `environment()` loader. No provider traffic. The earlier trace run ended 27 failed / 1,458 passed / 37 errors because PostgreSQL stopped during a telephony test, leaving its single-capacity attempt active when teardown could not reconnect. Subsequent queued requests had no attempt, producing secondary NoneType failures. That contaminated disposable DB was retained. An isolated call-media rerun passed 18 tests, and the fresh complete run passed without weakening capacity or assertions. A 45-second faulthandler dump during local backup/RAG work is diagnostic output, not a failed test.

Final frontend: **103 tests passed**, including all three pre-existing customer entry tests plus the new sequential-conversation regression. No previous test was removed. Production build passed with both API targets set to 8002. Separate post-build TypeScript passed. ESLint: zero errors, one pre-existing agent-voice effect warning. Ruff source/packages/tests: all checks passed. Strict mypy: 237 source files passed. Broad Ruff including historical migrations still reports four pre-existing import-order issues (0005–0008); those files are unchanged. `git diff --check` passes. A newly inserted Windows-encoded ellipsis caused a final-build UTF-8 error; the file was corrected to valid UTF-8 and the build/typecheck reran successfully.

After SQL tests finished, PostgreSQL was recreated using the unchanged credentials, project, network and named data volume. It now publishes only 127.0.0.1:5433, reports healthy and accepts connections. Scanner is healthy; real harmless INSTREAM scan returned clean. Its previous container and tmpfs backup remain retained. This scanner is a limited protocol fixture, not a validated production malware installation.

Acceptance API restarted with current code: http://127.0.0.1:8002; readiness HTTP200. An empty login request reaches FastAPI and returns the expected HTTP422 validation response. The worker restarted and its real process/DB lease health check exits0. Both explicitly report voice_enabled=false. Continuous profile remains prepared, started_at=null, runtime_id=null, no arm marker. Correct synthetic claim and published version/agent remain project-aligned; active/queued runtime count zero. No grant issuance/exchange, campaign arming, provider request, SMS, microphone capture or claim submission occurred.

Dashboard production build is ready, but startup remains rejected by automatic execution review (blocked by policy). Thus there is no running dashboard on3002 and no browser login/proxy/Chrome acceptance evidence from this repair. Do not circumvent that rejection using another launcher. The intended startup command, after execution policy permits it, is from apps/dashboard: set NEXT_PUBLIC_API_BASE_URL and CUSTOMER_API_BASE_URL to http://127.0.0.1:8002, then npm run start -- --hostname127.0.0.1 --port3002 (with separate flag arguments). Browser UI, 8 real-provider turns, two completed real sessions, 15-minute real voice operation and human audibility remain unverified. Offline transport/playback observations cannot replace these. Synthetic VAD improvements do not solve all sustained noise, background speech or echo. The historical Resume401 cannot be reconstructed without the missing original request trace; current diagnostics and restart/isolation regressions cover specific mechanisms, not the unavailable historical incident.

Full scope/status snapshot and exact file list: .venv/acceptance-evidence/repair-git-state.json. Precise continuation: .venv/acceptance-evidence/REPAIR-CHECKPOINT-20261106.md. No commit, staging, push, migration-file edit, dependency change, or original-checkout change. Four recovery stash hashes remain unchanged. **NOT READY for live manual acceptance** until dashboard startup is allowed and separately authorized hardware/provider testing establishes the outstanding behavior.


## Latest continuation: expanded verification and outstanding acceptance gates — 2026-11-06

The checkpoint was re-read and all 79 previously modified/untracked file contents were fingerprinted. No pre-existing implementation file changed in this continuation. The only code change is an additive correction in tests/reliability/test_worker_pipeline.py; this report and the ignored checkpoint/evidence are also updated. Detached HEAD remains ac97b37c66188424d966409fcee4769d8acc2c40. Four recovery stashes and all prior paths remain intact. No stage/commit/push, original-checkout operation, or existing application-database mutation was performed.

### New regression finding and correction

Expanded validation includes tests/unit, tests/integration/claims, tests/integration/m3_regression and tests/reliability. A fresh xymphony_test_voice_reliability_<random> database was created and migrated using the existing official chain, exclusively for the opt-in reliability suite; existing claims/M3 fixtures create their own uniquely named disposable databases. All are retained. No fixed existing xymphony_test database was truncated or migrated, and no existing acceptance database schema/tracking was changed.

Initial expanded run: **1,546 passed, 2 failed, 38 warnings**, 442.43 seconds. Both failures were the reliability test's obsolete expectation of turn.error_code=rate_limit. The authoritative runtime deliberately records llm_rate_limit and emits an Error payload with code=rate_limit, stage=llm and failure_category=rate_limit. The test now checks all of those fields, failed turn status, provider identity/retryability, one matching error event, uncertain/no-replay receipt status and persisted error category, no committed assistant response for the failed turn, worker survival and paused/room-free teardown. No runtime error contract or security policy was weakened. All **18 reliability tests passed** on rerun. XML test identities were reconciled: **1,548 distinct cases have passing latest results, zero skipped, zero unresolved failures**. This is a full run plus focused rerun, not a claim of a second all-green aggregate invocation.

Frontend rerun: **103 passed**, no failures/skips. npm run lint: zero errors and one existing react-hooks/set-state-in-effect warning in agents/[id]/voice/page.tsx. Production build with NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8002 and CUSTOMER_API_BASE_URL=http://127.0.0.1:8002 passed, followed separately by tsc --noEmit --incremental false, which passed. Twelve compiled chunks contain the intended 8002 origin; none contain localhost:8000. Ruff over application sources/packages/tests passes. Mypy passes all237 source files. The corrected reliability test also passes focused Ruff. Broad Ruff including historical migrations still fails on the same four I001 import-order errors in 0005–0008. Those unrelated, previously applied migration files remain unchanged. git diff --check passes.

Evidence: .venv/acceptance-evidence/continuation-python.xml/log, continuation-reliability-final.xml/log, continuation-validation-summary.json, continuation-frontend.log, continuation-eslint.log, continuation-build.log, continuation-typescript.log, continuation-ruff.log, continuation-ruff-broad.log, continuation-mypy.log.

### Original forensic findings: actual completion boundaries

| Finding | Current evidence and outstanding work |
| --- | --- |
| F01 API mismatch | Config/build/static-chunk regressions pass; browser request routing remains unverified because dashboard cannot start. |
| F02 absent dashboard | Exact approved loopback startup was attempted once again and rejected by automatic execution review: blocked by policy. No alternate launcher was used. |
| F03 access vs voice expiry | Normal production lifetimes remain distinct. Synthetic renewal/expiry/revocation/CSRF and isolation pass SQL/HTTP tests; actual browser retention remains unverified. |
| F04 throwing helper | Component tests invoke actual claimResponse and verify typed errors, cleanup and retry boundaries. |
| F05 autoplay recovery | Generation-fenced autoplay state tests pass; actual browser autoplay remains unverified. |
| F06 playback evidence | Worker queue drain and scoped browser-playing observation are separated. No complete per-turn remote playout or human audibility has been established; do not interpret element-playing ACK as completion. |
| F07 speech/noise | DC rejection and synthetic metrics pass. Sustained noise, background conversation, echo, quiet real speech and laptop accuracy remain unresolved/unmeasured. No trained classifier or verified acoustic solution is claimed. |
| F08 STT admission | Persistent SDK reuse and retained start-budget/reconnect/cleanup tests pass. Real AssemblyAI extended streaming remains unverified. |
| F09 campaign limits | Explicit continuous profile and default bounded-policy guards pass offline clock/state tests. Profile remains prepared/unarmed; no consumed campaign was reset. Actual 15-minute conversation remains unverified. |
| F10 synthetic restart access | Durable provenance, explicit re-entry, CSRF recovery, refusal/renewal and callback-failure recovery pass SQL/HTTP regressions. Browser restart journey remains unverified. |
| F11 sequential conversations | Explicit voice-new endpoint and UI receipt handling pass; two completed synthetic intakes preserve history/form state. Two actual audible sessions remain unverified. |
| F12 JWT rotation | DB-scoped stable signing authority and restart/refusal tests pass. Production signing authority is unchanged. |
| F13 scanner | Runtime healthy and real harmless INSTREAM scan clean. Local scanner remains a limited protocol/signature fixture, not complete production malware coverage. |
| F14 PostgreSQL exposure | Runtime verified healthy and bound only to127.0.0.1:5433 with existing data volume preserved. |

Groq fragment/tool handling, explicit provider-error completion, extraction authorization/revision/provenance, SQL persistence, human-correction precedence, SSE protocol/replay, lifecycle revocation and lease ownership remain covered by passing offline/HTTP/SQL tests. These are not live-provider or rendered-browser assertions. Customer confirmation/review/export/internal synthetic submission tests do not mean the original claim was submitted, nor that an insurer received anything.

### Genuine external restrictions and remaining limitations

Automatic approval review again rejected exactly the npm run start loopback3002 action with both correct API variables; it supplied no reason beyond blocked by policy. Changing executable, launcher, shell or hosting route to perform the same blocked action would bypass that restriction, so none was attempted. Dashboard is not running, and actual Chrome/proxy/customer browser acceptance cannot proceed until the startup action is permitted through the execution policy or performed by the user. Intended command from apps/dashboard: `$env:NEXT_PUBLIC_API_BASE_URL='http://127.0.0.1:8002'; $env:CUSTOMER_API_BASE_URL='http://127.0.0.1:8002'; npm run start -- --hostname 127.0.0.1 --port 3002`.

Fresh billable AssemblyAI/Groq/Sarvam/LiveKit sessions, microphone capture, new real grants or approval-window consumption are not authorized by the general instruction to complete safely executable work. They were not performed. Therefore eight actual provider turns/responses, actual form population from real speech, spoken corrections, real sequential sessions, fifteen-minute operation, browser playback completion and human audibility remain externally blocked/unverified. Noise-classifier effectiveness additionally requires representative labeled audio and hardware measurements; it is not established by synthetic waveforms. The historical Resume401 still lacks the original failing request trace; no exact historic rejection point is invented.

API readiness on8002 is HTTP200. PostgreSQL and scanner are healthy; worker health check exits0. The continuous campaign remains prepared with started_at/runtime_id null and no arm marker. No voice is currently executable through this unarmed campaign. **The complete plan is not complete and the application is NOT READY for live manual acceptance.** All safely available local regression checks above were completed; browser startup permission and explicit real-provider/hardware authorization are the next execution gates, with acoustic/per-turn completion limitations still to be resolved and measured.


## Actual browser acceptance checkpoint — 2026-11-06

Dashboard development startup now works normally on loopback3002. Restored the documented approved_voice_fixture fixture process on loopback8002 against the existing isolated acceptance DB and original fixed claim, with continuous profile prepared but unarmed. Both health/readiness return200; CORS permits localhost3002. Existing staff login succeeds using the documented synthetic browser fixture account. Staff authentication survives fixture restart with the stable signing authority.

Found/fixed a test-harness configuration mismatch: normal staff access-link routes inherited a destination policy excluding the documented fictional +14155550128 even though the fixture-only link path allowed it. environment(path) now applies the documented synthetic-only destination/country/budget AFTER exact isolated DB/claim checks. Messaging, telephony and voice remain disabled; production and env files are unchanged; existing encryption keys are retained. New wrong-scope/safe-policy unit cases pass. Focused fixture/JWT/approval checks:25 passed,1 warning. Focused Ruff and diff check pass. No unrelated full suites were repeated.

Browser-created claim4388aaa0-bfe1-4ea7-b5b8-b7e687e002ab, reference CLM-0213C93146F24B65849D7AA15ECEC489. Browser verified registration, live workspace loading, unconsumed generation1 secure-access record, queued-not-delivered messaging status, saved field editing, operator confirmation, correction invalidating confirmation, live correction arrival in a second tab, preservation of dirty local edits with explicit conflict resolution, saved review/readiness blockers and authenticated reload persistence. Real SQL confirms claim/form revisions5/5, corrected policy saved with awaiting_confirmation status, one unconsumed/unrevoked grant, zero customer sessions and zero notification provider attempts. Notification remains queued; no SMS was sent. Original acceptance claim reference remains unchanged. Staff review redaction of operator-managed fields follows the backend snapshot contract and was not bypassed.

Customer browser /claims/current returns401 customer_access_invalid because no customer cookie exists; API log confirms customer_cookie_present=false with a request ID. This is not the old unexplained Resume incident. No new grant was exchanged. Customer-specific editing/attestation/confirmation/submission cannot be browser-accepted without authorization to consume a grant; none is implied or bypassed. New test claim is not substituted into the original one-claim voice campaign. No voice start, microphone, provider request, campaign arming, real submission or external contact occurred. Customer/internal submission and actual audible voice acceptance remain incomplete, not passed.

## Customer browser acceptance — 2026-11-07

Scope: exactly one explicitly authorized customer grant in the existing isolated `xymphony_test_claims_4eb5621f8c4746b2` database. No voice, microphone, provider calls, messaging worker, SMS, external delivery or insurer submission.

Environment recovery: the API/dashboard were stopped. Started the normal API on loopback 8002 with `install_fresh_customer_fixture(..., recover_paused_owner=False)` bound to the previously staff-created synthetic customer claim, rather than the original one-claim voice harness's exchange/preparation hook. Started dashboard development on loopback 3002 with both API targets set to 127.0.0.1:8002. Normal customer authorization, cookies, CSRF, tenant scope and service methods were retained. The ignored reproducible launcher is `.venv/acceptance-evidence/customer_browser_20261107.py`; it does not issue a grant at startup. Do not click the fixture issuer again without new authorization.

Browser-verified using the in-app browser:
- Issued one fresh grant because yesterday's unconsumed grant had expired. Exchanged once through the real dashboard access page/proxy. Token fragment removed before exchange, no token printed. Correct claim: `4388aaa0-bfe1-4ea7-b5b8-b7e687e002ab`, reference `CLM-0213C93146F24B65849D7AA15ECEC489`.
- Saved a fictional incident description, corrected front bumper to rear bumper, reloaded and verified the saved correction and authentication survived.
- Saved the remaining customer-editable synthetic fields, attested accuracy, and marked conditionally inapplicable other-party details. These did not bypass operator review.
- Review initially blocked incomplete fields, documents and lifecycle. Used only the necessary normal operator review and reopen actions on this synthetic record; no repeat of the previous staff acceptance suite.
- Uploaded a visibly synthetic PNG. Used the documented test-only clean scanner adapter for exactly its scoped job, then accepted it through operator UI. This is not validation of a real malware scanner. Weather damage correctly made the police report inapplicable.
- Confirmed the current saved review, then submitted the synthetic intake for local claims review. UI showed committed submission, reload preserved it and made fields read-only. No insurer submission.
- A second browser tab with another claim_id in the URL still showed only this grant-authorized claim.

Database/API evidence:
- Exactly 1 new grant, 1 consumed new grant, 1 new unrevoked customer session; all previous grant consumption timestamps unchanged. Replaying the same consumed grant through the dashboard proxy returned 401 and did not revoke the valid session.
- Unauthenticated proxy GET returned 401; foreign-origin write returned 403. CSRF, session expiry, cross-claim scope and stale-review rejection were additionally verified by the isolated PostgreSQL regression tests, not by expiring this live browser session.
- Final claim/form revisions: 25/21; one final snapshot; submission persisted; corrected description persisted. No voice attempts or notification-provider attempts for this claim. Original voice claim's reference unchanged, last updated 2026-11-05T08:35:32.265923+00:00.
- API /v1/health and /v1/ready: 200.
- Redacted count/state evidence: `.venv/acceptance-evidence/customer-browser-20261107-baseline.json` and `customer-browser-20261107-result.json`. No secret values in these files.

Validation executed:
- `node --test app/lib/claims-api.test.mjs app/lib/claims-proxy.test.mjs app/lib/claims-state.test.mjs app/lib/customer-review.test.mjs app/lib/claim-form.test.mjs`: 32 passed; existing Node module-type/mock-timer warnings.
- Selected actual PostgreSQL tests in `test_customer_delivery.py`, `test_review_evidence.py`, `test_browser_intake.py` covering exchange/CSRF/staff denial, concurrent single-use exchange/session expiry, scope, replacement-session isolation, unauthorized review/download, stale review and idempotent recoverable submission: 9 passed, 85 deselected, 4 deprecation warnings. Tests used a separately created disposable claims database, never truncated the acceptance database or consumed its other grants.
- Focused ESLint passed. `npm run build` with both loopback API variables passed. TypeScript passed before build and is rerun separately afterward. `git diff --check` passed with an existing line-ending advisory only.

No application defect was found in this customer flow; no application source/configuration/dependency changes were needed. Only acceptance documentation and ignored local evidence/launcher were added this run. Voice, provider, real scanner and hardware acceptance remain unperformed and require their respective authorization/setup. Existing uncommitted implementation and four stashes preserved; nothing staged, committed or pushed.
Final check: separate post-build TypeScript exited 0; API health/readiness and dashboard access route each returned 200. Browser customer session remains available at http://localhost:3002/claims/current; it is intentionally read-only after synthetic submission.

## Live voice acceptance — 2026-11-07 (BLOCKED; authorization consumed)

Explicit scope: one fresh synthetic grant, one live voice session, at most eight user turns; AssemblyAI/Groq/Sarvam and the required LiveKit transport; no SMS or external notifications. No second grant/session or retry was performed.

Preflight: isolated DB `xymphony_test_claims_4eb5621f8c4746b2`, original claim `9aa7ea9d-b92d-4d9b-99fd-d965f400fe9c` / `CLM-0B0827DEFFDA4303B17953206128CDC0`; agent `c0e62c91-df97-4a8d-9dda-f7010fcb05a0`, immutable published version `d8fb1e2b-8610-4970-93d3-4bc38d81cb93`, Groq model `openai/gpt-oss-20b`, claim extraction tool present. No active room/lease. Normal guarded fixture restored on 8002 and one worker started. API health/ready 200. Dashboard stayed on 3002. Required credential presence and TLS reachability verified without model-list/inference/provider-availability HTTP requests. Redis is not an application dependency; no Redis service was added.

Exactly one fixture grant was issued/exchanged in the in-app browser, loading the correct original claim. The existing unconsumed continuous campaign was armed normally, never reset/rearmed after consumption. Runtime `3d6d445e-4629-5ee9-95c2-c49d17f2496c` retained its pinned published version. The submitted customer-test claim from the prior run was not reused for voice.

Confirmed UTC timeline:
- 05:44:24.379: authorized voice-token request accepted; campaign running.
- 05:44:24.565: worker dispatched; 05:44:26.907 runtime started.
- 05:44:28.655: worker LiveKit connection/outgoing audio track ready. Track readiness is not audio generation or audibility.
- Browser microphone permission promise did not resolve within the component's 30-second microphone deadline. UI showed `Microphone permission did not complete. Check the browser prompt and try again.` The desktop host inspection did not expose a pending permission prompt. The exact host/OS permission cause remains unverified; do not label this an STT/model failure.
- 05:45:10.359: browser participant left after local microphone timeout/disconnect.
- 05:45:11.223: assignment watcher requested shutdown; 05:45:11.282 LiveKit disconnected; bridge ended.
- 05:45:11.740: worker supervisor logged `voice_worker_failed`, exception type `VoiceExecutionRevoked`. Watchdog closed as `provider_or_worker_error` (secondary misclassification, not evidence of a provider request/failure).
- The browser's End conversation and review action completed the intake. No retry/new conversation was clicked.

Proven secondary defect and offline repair:
`AgentRuntime.stop()` attempted its final lifecycle sync after the authoritative customer pause had fenced writes. The typed expected revocation escaped teardown and became a fatal supervisor event. Stop now catches only `VoiceExecutionRevoked` around the final lifecycle sync, logs `runtime_shutdown_fenced` with the reason, leaves authoritative DB state untouched, and finishes local shutdown. Startup, provider execution and persistence guards remain enforced; unrelated errors still propagate. No live retest or campaign reopening was performed.

Regression evidence:
- Five shutdown-fencing cases reproduced `VoiceExecutionRevoked` failures before the fix; the startup-denial case already passed.
- Focused runtime/persistence/playback/approval Python suite: 50 passed after fix.
- Complete opt-in PostgreSQL reliability suite: 20 passed, 1 existing deprecation warning. Actual `run_worker` now tested through normal customer-pause service teardown with committed-message preservation, provider-failure receipts, no `voice_worker_failed` state, and released room. Synthetic providers/media only; existing isolated reliability DB retained, no truncate/reset.
- Frontend voice/watchdog/conversation suite: 39 passed. New unanswered-permission regression verifies one token request, one stop, timeout UI, no automatic retry, and stopped capture even when the pending permission promise resolves afterward. Existing Node module/mock-timer warnings only.
- Focused Ruff and Mypy runtime-file checks passed. Focused frontend ESLint passed. No frontend application source changed, so today's earlier passing production build/TypeScript were not needlessly repeated for test-only frontend changes.

Actual live outcome:
- LiveKit worker connection: verified. Microphone capture: not achieved. AssemblyAI audio/final transcript: no evidence of any invocation/audio. Groq inference/tool generation, Sarvam synthesis, playback, extraction, correction and eight-turn behavior: not reached.
- PostgreSQL after attempt: zero new conversation messages, zero new turn receipts, form revision unchanged at 3. Claim revision 7 to 8 reflects ending the intake, not extracted fields. Old messages/values remain; displayed saved assistant messages predate this attempt.
- Runtime completed; room reference absent; active assignment count 0; cleanup_pending=false; campaign closed and voice disabled. New customer session remains unrevoked; exactly 1 new grant consumed and older grant consumption timestamps unchanged.
- No SMS, Twilio, notifications, claim submission, inference or synthesis requests were made. LiveKit connection usage may be billable; exact charges are not available from local evidence. TLS-only preflight checks are not successful provider API verification.

Evidence: `.venv/acceptance-evidence/live-20261107-api.log`, campaign `.worker.log`, `live-20261107-{baseline,result}.json`, `live-20261107-reliability.xml`. No tokens, credentials or new transcript text in the redacted summary evidence.

Next live test requires fresh session authorization and a supported browser with physical microphone permission actually available. Do not create/consume another grant automatically; the current authenticated customer session still exists. Do not reopen the closed campaign. **VOICE TEST BLOCKED**; audible conversation/form extraction is not accepted by these offline tests.

## Customer voice handoff repaired and enabled — 2026-11-07
User authorized one live session using the already prepared grant2237648b-1f7e-4b1c-ad09-4754775d801c, up to8turns. No additional grant was created or exchanged by the agent. SQL showed the USER had already exchanged this grant; the actual authenticated browser is native Google Chrome window134130, not the in-app tab. Chrome localhost microphone permission is enabled; Windows microphone consent is Allow. No capture was started to test it, so actual hardware acquisition/playback remains the user's acceptance step. Prior in-app permission timeout is not evidence that Chrome is blocked.
Root causes: the prior manual-only API explicitly set VOICE_ENABLED=false and ENABLED_LLM_PROVIDERS=[]; worker stopped; old campaign closed; existing customer intake was owned by an older session. Normal operator revoke of old grant985778b4-0bee-4649-8023-b57972155525 succeeded, without touching current grant or claim fields.
Discovered existing pending intake e43ba914-8b86-5597-9c16-2857722c37b8, created before this task, initializing/no room/no lease; used it rather than creating another intake. Previously completed intake3d6d445e remains completed and unchanged. Fresh approval file customer-live-ready-20261107.json scopes the originalclaim/project/version, this existing intake and the exact existing grant; old closed approval record preserved. Until-stopped profile, declared8turnuserlimit, no first voice request yet.
Fixes: normal customer GETvoice can expose this claim's completed historical intake after its former owner's access becomes invalid; explicit CSRF-protected voice-new can recover invalid ownership before appending, never reset completed records or displace a valid owner. Added real SQL regression covering revoked and still-valid owners, idempotency and preserved completed state. Fixture approval preflight now permits normal backend recovery from a revoked old owner (previously blocked before prepare could recover), while enforcing configured exact grant scope. Normal API prepare remains authoritative; valid different owners remain rejected.
Validation: all14sequential-intake SQL tests passed;17approval integration/clock checks passed; final focused3SQL checks passed including wrong-grant refusal and rotated-owner recovery. Ruff on5changedPythonfiles and Mypy2API files pass; diffcheckpass. No frontend app/manifest/config/env/migration edits or broad suites rerun unnecessarily.
Services: guarded API8002 and worker launched with tests.manual.approved_voice_fixture --state customer-live-ready-20261107.json; arm command completed normally. State armed, recentheartbeat, started_atnull, runtimebounde43..., customergrant/sessionvalid, publishedagentc0e62c91/versiond8fb1e2b and project/runtime mapping match. One active voice-worker process;0voiceassignments; no room yet. Providers are actual groq/assemblyai/sarvam, no fake adapters. APIhealth/ready200;dashboard3002/customerpage200; PostgreSQLhealthy;localLiveKit7880HTTP200. Actual configuredLiveKit and Groq/AssemblyAI/Sarvam TLS connections succeeded; no provider API/model-list/inference/media calls performed during preparation. Redisnotrequired. SMS/telephony/notifications remain disabled.
Final native Chrome URL http://localhost:3002/claims/current, correctreferenceCLM-0B0827DEFFDA4303B17953206128CDC0, visibleenabled Start Claim button, microphoneoff, no stale disabled-service error. Do NOT replay the consumed shortcut. User must click Start Claim ONCE in this same authenticated Chrome window; allow microphone if prompted, speak, stopafter8turns with Endconversationandreview. RealSTT/model/TTS/extraction/audibility remain unverified until that physical test. No automatic voice start, no newgrant/intake/room, no commit/push/reset/clean; allpriorwork and4stashes preserved.
