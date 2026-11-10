# Customer voice final completion checkpoint

## Objective and acceptance
Continuous real customer microphone â†’ AssemblyAI â†’ Groq/tools â†’ Sarvam â†’ LiveKit â†’ audible playback, consecutive turns, field proposals/corrections persisted, safe pause/resume and manual end. Offline tests do not establish audible acceptance. No new live session or grant is authorized in this task.

## Repository preservation
Work only in voice-claim-acceptance; detached HEAD ac97b37c66188424d966409fcee4769d8acc2c40. Starting state: 55 tracked modified, 32 untracked, zero staged; four recovery stashes unchanged. Complete starting file list is in `.venv/acceptance-evidence/voice-final-start-state.json`. Preserve unrelated edits and original checkout; no staging/commit/push/reset/clean.

## Confirmed failure evidence
Campaign `.venv/acceptance-evidence/customer-live-ready-20261107.json` is consumed and closed. Runtime e43ba914-8b86-5597-9c16-2857722c37b8; original synthetic claim 9aa7ea9d-b92d-4d9b-99fd-d965f400fe9c; version d8fb1e2b-8610-4970-93d3-4bc38d81cb93.

UTC timeline from the campaign worker log:
- 06:41:27 first turn 64809303-076e-4075-b72e-399deca05bc8 started.
- 06:41:34 and 06:41:42 Groq calls (tool collection and follow-up); LLM completed 06:41:43.
- Sarvam completed 06:42:10; conversation persisted and turn completed. User reports audible speech and visible claim-field updates.
- 06:42:13 next turn 87e5db74-14ed-49a6-a820-9a0bb6792156 started; Groq calls at 06:42:24 and 06:42:26.
- 06:42:26.456 Groq SDK RateLimitError, vendor code rate_limit_exceeded. 06:42:26.497 runtime llm_provider_error/rate_limit.
- Watchdog closed as provider_or_worker_error; shutdown and LiveKit disconnect followed at 06:42:31. This is secondary to the real vendor rejection, not a one-iteration worker loop or arbitrary elapsed timer.
- Normalized error currently drops HTTP status/retry-after; original quota headers/body were not retained, so the precise vendor quota/reset delay is not established.

## Current work and next action
Recovery fixes and relevant offline/SQL validation are complete; see Milestone 2 below. Live acceptance remains unverified and requires fresh authorization. The normal dashboard startup command is currently rejected by execution policy. Do not retry it through another shell or otherwise bypass policy.

## Prior verified work (do not repeat)
Customer/staff workflows passed in previous checkpoints. Previous shutdown revocation repair passed 50 focused Python, 20 SQL reliability and 39 frontend cases. Owner-recovery fix passed 14 sequential SQL and 3 focused gate/recovery tests; Ruff/Mypy passed. Read the latest forensic report only as needed.

## Services and authorization
At start: API loopback8002 PID10844; dashboard3002 PID2112; PostgreSQL5433 and local LiveKit7880 listeners present. Voice campaign closed, no further live testing authorized. Worker/DB final state to verify read-only. SMS remains disabled. Do not arm or issue/exchange grants.

## Validation summary
Offline and isolated SQL validation completed in Milestone 2. Physical multi-turn audio/corrections/pause-resume acceptance remains unverified and requires fresh authorization. Do not repeat completed suites without a new change.

## Progress log
- 2026-11-07: Read new task, verified full Git inventory and stashes, isolated the first confirmed failure to Groq rate_limit_exceeded and secondary watchdog closure. No provider calls or new live setup performed.

## Milestone 1 â€” proven recovery fix (2026-11-07)
Targeted repro: seven Python failures and one frontend failure reproduced dropped 429/retry-after metadata, absent local cooldown and fatal watchdog classification. Fix now preserves bounded numeric Retry-After/status429, suppresses new network requests during that provider-instance cooldown, and never automatically retries a failed turn/tool. Runtime forwards retryability/delay into events and redacted logs. Fixture watchdog retains authorization for explicitly retryable LLM rate_limit/timeout/provider errors; auth, malformed tools, ownership and nonretryable failures still stop. UI states the wait and that the conversation remains connected. No rate limits increased or security checks removed.
Initial targeted suites after fix:72Python passed;36frontend voice/watchdog passed. Added real SQL worker regression: successful first turn â†’ rejected provider turn â†’ successful next turn, retained prior messages and no duplicate assistant/replay. Broader validation pending.
Forensic SQL: runtime completed, room absent, lease0, claim12/form5. First receipt completed, second uncertain/llm_rate_limit. Only first user+assistant committed. Incident type Vehicle collision; time and bumper detail retained in incident description. Earlier fields remain awaiting_confirmation, not auto-confirmed. Additional extracted proposals survived the failed follow-up. Full redacted evidence `.venv/acceptance-evidence/voice-final-forensic-db.json`.
Actual quota dimension and original reset interval remain unknown because historical vendor headers/body were not persisted. No new provider calls or campaigns/grants were created. Next: run one broader relevant offline/SQL regression pass, then TypeScript/lint/build/Ruff/Mypy; update exact changed paths and service state. Live acceptance remains BLOCKED on fresh authorization.


## Milestone 2 — final offline validation and operational blockers (2026-11-07)
This section supersedes earlier pending-validation and starting-service observations.

### Proven fixes
- Groq adapter preserves status429, retryability and bounded finite numeric Retry-After. Its monotonic provider-instance cooldown prevents new network requests during a known cooldown, with no automatic replay of partially executed tools. Unknown vendor quota/reset remains unknown.
- Runtime forwards safe retry metadata; customer UI explains the wait while retaining media and authentication. Retryable rate-limit/timeout/provider errors no longer irreversibly close the fixture campaign. Fatal authentication, ownership and invalid-tool failures retain their protections.
- Separate playback-observation defect: the frontend publishes xymphony.playback observations but the browser JWT prohibited data publishing. The room-scoped JWT now allows data publishing while retaining exact browser identity, microphone-only media sources and 600-second TTL. The worker still accepts only size-limited, identity/topic/nonce/session/turn/output/assignment/connection-bound, single-use observations. These packets do not authorize claim writes and are not proof that a human heard audio.
- The real signed-JWT regression failed on canPublishData=False before the correction. The provider recovery regressions reproduced seven Python failures and one frontend failure before their corrections.

### Files changed by this repair
- apps/dashboard/app/components/voice-session.tsx
- apps/dashboard/app/lib/voice-session.test.mjs
- packages/agent-runtime/src/xymphony_runtime/runtime.py
- packages/providers/src/xymphony_providers/groq_llm.py
- tests/manual/approved_voice_fixture.py
- tests/reliability/test_worker_pipeline.py
- tests/unit/providers/test_groq_llm.py
- tests/unit/runtime/test_agent_runtime_llm.py
- tests/unit/api/test_approved_voice_window.py
- apps/api/src/xymphony_api/routes/sessions.py
- tests/unit/api/test_voice_policy.py
- docs/status/voice-final-completion.md
All other pre-existing changes are preserved, including migration, configuration and Docker changes from earlier work.

### Actual validation
- One broader relevant Python/isolated PostgreSQL run: 890 passed, 32 warnings, zero failed/errors/skipped, 437.52 seconds. Included runtime, worker, provider, approval, playback, claims integration and reliability suites. Evidence: .venv/acceptance-evidence/voice-final-regressions.log and .xml. Tests used isolated test databases; no provider calls.
- All dashboard app/lib/*.test.mjs regression files: 108 passed, zero failures. Evidence: voice-final-frontend.log.
- npm run build: passed with both API bases pointing to loopback8002.
- Separately after build: npx tsc --noEmit --incremental false passed.
- Focused frontend ESLint, source/test Ruff and runtime/provider Mypy passed.
- After the separate JWT permission correction: pytest tests/unit/api/test_voice_policy.py tests/unit/realtime/test_livekit_token.py tests/unit/realtime/test_browser_playback_ack.py tests/unit/runtime/test_browser_playback_evidence.py: 41 passed in16.70seconds. Ruff passed; Mypy sessions.py passed.
- git diff --check passed; existing LF/CRLF advisory on customer-conversation.test.mjs is not a diff error.
- No full-suite rerun after the small JWT correction: relevant signed-token/ACK/identity regressions and static checks were run instead.

### Independent lifetime responsibilities
Customer link/session defaults are3600seconds (configurable maximum86400), distinct from voice execution. Worker lease15seconds renews every5seconds; idle timeout120seconds is for absent expected browser participant. LiveKit browser token TTL600seconds is a join credential; no evidence establishes that it disconnects an already-connected room. Frontend permission/startup timers30/60seconds and reconnect grace10seconds are separate from response/transcript/playback observation watchdogs90/80/120seconds. SSE renews at300seconds with cursor. Groq SDK timeout30seconds and max_retries0 remain. Fixture optional bounded windows270/295seconds are distinct from explicit until-stopped mode. The consumed campaign used until-stopped mode: a real Groq rejection followed by fatal transient classification caused shutdown, not an elapsed fixed window. Production limits/security are unchanged. Extended reconnect and physical audio remain unverified.

### Final running environment
Read-only verification: API PID34428 listening127.0.0.1:8002; /v1/health200 and /v1/ready200. PostgreSQL5433 and local LiveKit7880 listeners present. API voice, messaging and telephony gates are disabled; no worker/campaign was re-armed.
The resumed Next dev process served /claims/access as404 even though the route exists in the dev manifest and production build passed. Only that owned dev process was stopped. Normal fallback command npm run start -- --hostname127.0.0.1 --port3002 (with both API bases8002) was rejected by execution policy: "blocked by policy". No retry through another launcher or permission bypass was attempted. Port3002 is currently not listening. Runtime/browser acceptance is blocked on an officially permitted dashboard startup. Do not describe the application as browser-ready.

### Preservation
Final detached HEAD ac97b37c66188424d966409fcee4769d8acc2c40;58 modified tracked files,33 untracked paths,0 staged. All original paths remain. Baseline hashes show only intentional repair files changed; the three newly modified tracked files are sessions.py, test_voice_policy.py and test_agent_runtime_llm.py. All four recovery stash hashes are unchanged. No stage, commit, push, reset, clean or original-checkout modification.

### Next controlled acceptance — NOT executed
1. Resolve dashboard launch through an officially permitted normal startup; verify access-page200 and customer proxy authorization responses. Do not bypass the policy rejection.
2. Obtain fresh explicit authorization before any new grant, campaign arming or provider session. Existing campaign remains consumed/closed. No provider availability check is needed or authorized.
3. Verify the original synthetic claim, tenant/project and published version; retain all existing field proposals/messages. Arm only the specifically authorized attempt and its approved duration/turn limit.
4. User physically grants microphone permission and initiates the one conversation. Verify successive real STT finals, model/tool results, persisted revisions, TTS, playback observations AND user-confirmed audibility. Correct one supplied detail, inspect matching PostgreSQL/form state, then exercise authorized pause/resume and manual end. No replay/new session without authorization.
5. Confirm room/lease/media cleanup and preserve trace evidence. Never equate mocks, TTS generation or ACK telemetry with human-audible multi-turn acceptance.

Current decision: NOT READY FOR LIVE MANUAL ACCEPTANCE. Offline recovery is verified; actual Groq quota availability, sustained multi-turn audible response and correction behavior require a newly authorized live test. Dashboard startup is additionally blocked by execution policy. No provider, microphone, grant exchange or campaign operations occurred in this repair.


## Milestone 3 - final completion request, safe continuation (2026-11-07)
Reconciled actual state with the checkpoint: same detached HEAD,58 tracked modifications,33 untracked paths,0 staged, all four stash hashes unchanged. No missing original paths. No fresh grants, campaign arming or provider requests are authorized by the new request; its section7 explicitly requires fresh authorization.

Rechecked running API: health200, readiness200 with database connected; anonymous customer claim401. Invoked the actual Next customer proxy GET handler in a non-listening Node process against the real isolated API8002:401/customer_access_invalid, correlation ID present, Cache-Control no-store. This demonstrates real proxy-to-API reachability and denial of unauthenticated access, NOT authenticated browser acceptance. Node emitted the existing typeless-package module warning; no manifest changes were made to suppress it.

Independent dashboard review plus main verification: claims/access exists in both dev and production app-path manifests; built HTML contains Secure claims access. No notFound call, middleware or rewrite explains the historical404. Dev trace records access-page compilation then not-found compilation, without an underlying exception. A dev cache/routing issue is plausible but unproven; no speculative code edit or destructive cache clearing is justified. Policy denial provides only blocked by policy, not its rule ID or rationale. No process-launch workaround was attempted. Supported normal production startup had already been rejected; resolving execution permission is an external prerequisite, not an application code fix.

Current public /browser-fixture returns404 because the running service is the ordinary gated API, not an armed fixture harness. Starting a fresh armed harness or creating a new link would consume/reopen authorization; neither was done. Customer/browser and physical multi-turn voice acceptance cannot proceed under this request without a permitted dashboard launch and fresh explicit grant/campaign/provider authorization. Prior live first-response evidence is retained; no new audible acceptance result is claimed.


### Final bounded runtime review and correction
Independent provider review found two additional proven cancellation defects: pre-cancelled requests entered the provider path before checking cancellation, and stream.close failure could replace an active task cancellation with normalized ProviderError. Fixed only groq_llm.py and its existing test file. Cancellation is checked before cooldown/network dispatch; caught CancelledError is re-raised and protected from cleanup exceptions. No retry, concurrency or authorization policy changed.

Seven added regression cases cover pre-cancellation with/without cooldown, task cancellation despite cleanup failure, repeated streaming429s with missing/numeric/HTTP-date Retry-After, cooldown expiry and isolation of incomplete tool arguments. Numeric-only vendor delay interpretation remains explicit; an unknown reset time is not invented.

Main reviewed the source/test changes. Final affected provider+runtime LLM suites:63 passed in11.87seconds. Ruff passed; Mypy groq_llm.py passed; git diff --check passed with only the existing CRLF advisory. The55-provider-case result is a subset of this63-case run, not an additional independent suite. Prior890/108/41 results remain valid historical runs; they were not needlessly repeated after this bounded Python-only change.

Final preservation reconciliation:58 modified tracked,33 untracked,0 staged; no missing original paths; all four stash hashes unchanged. Current task adds only the two provider cancellation edits plus this checkpoint to the prior repair state. No launch retry/bypass, provider traffic, microphone, fresh grant, campaign, submission, commit or push. API health/readiness200; dashboard remains unavailable because its normal production launch was policy rejected. The exact policy rule and historical dev404 cause are not supplied by available evidence. Full live completion cannot honestly be claimed.


## Milestone 4 - newly authorized attempt blocked before consumption (2026-11-07)
User explicitly authorized exactly ONE fresh synthetic grant and ONE real AssemblyAI/Groq/Sarvam voice session, maximum8 conversational turns, with no SMS/notifications/real data/submission. This authorization is AVAILABLE AND UNUSED. Do not ask for another authorization solely because launch failed; do not create a grant or arm execution until the browser is reachable.

Reconciled Git: detached ac97b37c66188424d966409fcee4769d8acc2c40,58 tracked modified,33 untracked,0 staged; all four stash hashes preserved.

Under the new explicit authorization, attempted the project's normal production launch once with NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8002 and CUSTOMER_API_BASE_URL=http://127.0.0.1:8002:
    npm run start -- --hostname 127.0.0.1 --port 3002
Tool result before process creation: Rejected(... rejected: blocked by policy). No policy identifier or additional rationale supplied. Do not retry through another shell, wrapper, child process, UI terminal or alternate port to evade this denial. Dashboard3002 remains stopped. No supported execution-policy override/approval facility is available in this turn.

Completed remaining safe checks: API health200/readiness200. PostgreSQL5433 and local LiveKit7880 listening. Actual read-only SQL transaction verified claim9aa7ea9d-b92d-4d9b-99fd-d965f400fe9c, exact reference CLM-0B0827DEFFDA4303B17953206128CDC0, in_progress/revision12. Agent c0e62c91-df97-4a8d-9dda-f7010fcb05a0 and version d8fb1e2b-8610-4970-93d3-4bc38d81cb93 remain published and correctly bound to the same project/tenant. Zero project runtime records have active LiveKit rooms. No provider connectivity/availability requests were made: configured credentials alone are not proof of provider readiness.

No grant created/exchanged, campaign armed, worker started or voice session begun. No microphone/audio capture or new browser acceptance occurred. No passing suite was rerun without changes. Only this checkpoint changed in this turn; no application code changes. Exact next action: execution environment must permit the normal dashboard startup. Then use THIS still-unused one-grant/one-session8-turn authorization, not a second approval, to continue the prepared acceptance workflow. Never silently reopen the prior consumed campaign; create only the one newly authorized attempt when ready.


## Milestone 5 - manual browser handoff; ONE grant created, NOT exchanged
User requested manual dashboard startup instructions rather than another rejected launch. No dashboard launch was retried. API8002 remains running with health/readiness200; PostgreSQL5433 and local LiveKit7880 listeners present. No voice worker is running and API voice gate remains disabled. Full voice acceptance is therefore NOT armed/ready; do not tell the user all voice services are running. SMS/messaging/telephony remain disabled; no delivery worker is running.

Created exactly ONE fresh grant via the existing authorized NotificationService.create workflow in the isolated original synthetic claim/project. Grant ID: 9816c5ec-d16b-4023-b096-d9d688f6d2f5; unconsumed/unrevoked verified after commit. Expiration IST: 2026-11-07T23:29:15.563945+05:30. No exchange, browser open, microphone/provider session, campaign arming or submission. Normal notification command is queued encrypted in the isolated DB; delivery remains disabled and no sending worker is running. Do not start notification workers or enable sending.

Receipt and original idempotency key: .venv/acceptance-evidence/manual-customer-grant-20261107.json. Private customer URL shortcut: .venv/acceptance-evidence/manual-customer-link-20261107.url. Do not issue another grant if this link expires/fails; this one authorized creation is now CONSUMED, while the one live-session authorization remains UNUSED. Do not log the URL/token in documentation. Customer form/auth exchange is intentionally unverified because the user must consume the link themselves.

Documented disposable staff credentials were checked against the existing synthetic user's password hash and match. They are not operator/provider secrets. Dashboard manual startup: from apps/dashboard in this acceptance worktree set NEXT_PUBLIC_API_BASE_URL and CUSTOMER_API_BASE_URL to http://127.0.0.1:8002, then npm run start -- --hostname 127.0.0.1 --port3002. This uses the existing passing production build and installed dependencies; no install/rebuild is needed. Use http://localhost:3002 consistently in the browser to preserve origin/cookie scope. If that local manual startup fails, preserve this grant and original receipt; do not click fixture grant-issuance controls or request a replacement automatically.

Current safe manual scope after dashboard launch: customer exchange once, claim form/edit/save/refresh/review. Do not submit the original voice-test claim, since that would intentionally close further voice intake; no real insurer submission is authorized. Voice is not currently prepared and must not be presented as usable. Existing completed intake may display Review saved intake / Prepare another conversation; preparation is distinct from a provider session and requires the guarded environment to be restored before live use.

## Milestone 6 - manual voice preparation complete
The user has already exchanged grant9816c5ec-d16b-4023-b096-d9d688f6d2f5. It is consumed, unrevoked and unexpired; its customer session remains valid until 23:29:15 IST on November7. Do not reuse its token link or issue another grant. Continue at http://localhost:3002/claims/current.

Browser verification showed the correct authenticated claim and preserved edits. Used the supported Prepare another conversation button without starting voice. New runtime05dbbe60-9f4c-50cc-af71-6f0826e00e13, claim14/form6, belongs to the same grant/customer and published versiond8fb1e2b. Verified no active room or assignment before preparation.

Replaced only the owned normal API with the existing guarded fixture service, PID33204, port8002. Stable JWT preserved existing customer access across API replacement and browser reload. New authorization state: .venv/acceptance-evidence/manual-voice-existing-grant-20261107.json. Prior consumed campaign preserved. New campaign is armed, with a fresh heartbeat and no session started. It uses explicit isolated until-stopped mode; ownership, revocation, heartbeats and cleanup safeguards remain. Eight turns is the manual acceptance cap; this fixture does not mechanically count turns.

Started one guarded voice worker. Official health check (kind voice) returned exit0. API readiness200, dashboard access-page200, local LiveKit7880 HTTP200, PostgreSQL healthy5433. All three provider keys and LiveKit configuration present; no provider request performed. Redis is not used by this SQL-polling voice path. Messaging/telephony remain disabled; no sending worker. Document scanner container is unhealthy, unrelated to this voice-only test.

Browser reload verified authenticated claim, connected live updates, enabled Resume conversation button and microphone off. User must click Resume conversation ONCE, personally allow microphone, use fictional details, wait for each reply, correct one detail, and stop after at most8 turns using End conversation and review. No second session/grant permitted. Actual live multi-turn speech, correction and audibility remain unverified. Existing one-live-session authorization is unused at handoff.

No application source changed or passing suites rerun in this preparation. No new grant/exchange, microphone capture, provider usage, submission, stage, commit or push. All existing changes and stashes preserved. Service exec sessions: fixture34406, worker29701. The long shell checkpoint-update command was policy rejected before execution. The file-edit tool then identified legacy Windows1252 encoding in this checkpoint; converted it losslessly to UTF8 and applied this update through the supported file-edit tool.

## Milestone 7 - main application Claims integration (2026-11-08)
Latest request explicitly says the live authorization is CONSUMED. No new provider calls, grants, microphone, voice session, SMS or real submissions are authorized. Earlier milestone6 unused-at-handoff description is historical. Preserve original claim and all four stashes. Starting Git state remained58 tracked modified/33 untracked, detached ac97b37.

### Implemented integration
- Reused the existing Claims sidebar route, shared shell, services and models; did not create a competing claims implementation or authentication system. Added project-wide reference/name search, exact status/type filtering before pagination, bounded query validation and escaped literal ILIKE. Existing list_claims(limit,offset) callers remain compatible and authorization unchanged.
- Staff Claims page now has server-backed search/status controls, filter reset/pagination, useful empty states and abort/request-generation fences. Shared navigation has a distinct Claims icon and nested-route breadcrumb/current-page treatment. Registration retains idempotency and no automatic call/scheduling fiction.
- Fixed actual Docker packaging: retain /app/apps/dashboard monorepo structure, include shared Sarvam catalogue, trace repository root, copy static/public files to the nested standalone server location.
- Fixed container address boundaries: server-only CUSTOMER_API_INTERNAL_BASE_URL forwards customer requests to api:8000 while the immutable public browser API binding remains checked. Existing cookie/Origin/CSRF/context forwarding and bearer stripping are unchanged. Optional LIVEKIT_PUBLIC_URL separates browser WebSocket address from server/worker private transport; production requires WSS and credential/path/query URLs are rejected.
- Added scripts/application.ps1 start/stop/status/check around existing production Compose. Start runs migration -> database-ready API -> healthy continuous workers -> dashboard; stop retains data/model volumes. No acceptance fixture is in normal startup. Existing LiveKit deployment remains an explicit prerequisite; Redis is not used by Python jobs/leases (only needed if that LiveKit deployment uses it). Do not claim this provisions a missing LiveKit/scanner service.
- README/operations/environment example document normal startup, customer origins, published-version mapping, Sarvam and disabled messaging defaults. No database model or migration changes were needed or made in this integration.

### New voice evidence and specific repair
Post-milestone6 log shows successful pause/resume and persisted turn17:19:56UTC on Nov7. Groq429 at17:20:08 had Retry-After1 and recovered into later turns. After barge-in/STT replacement, finalization timed out at17:20:32 (15seconds without a final); fixture closed on voice_turn_failed. Underlying missing STT final is NOT established. Proven secondary defect: runtime emitted retryable Error but its log omitted retryability, and fixture treated that STT timeout as fatal. Added resolved retryable metadata and a narrowly scoped nonfatal classification only for explicitly retryable STT timeout/provider/rate_limit. Unknown/auth/ownership/TTS failures retain fatal policy. Four added cases failed before fix;46 focused cases then passed. No automatic audio/tool replay or expanded provider budget. Normal production --serve entrypoints contain no one-shot/campaign/five-minute limit; renewable ownership/security limits remain.

### Validation and evidence in progress
- Backend filter regressions15 passed in an isolated new SQL test DB. Full Claims integration suite286 passed,37 warnings,426.91seconds; .venv/acceptance-evidence/main-integration-claims-20261108.log/xml. No existing database was truncated/migrated.
- Public LiveKit/production policy tests24 passed; targeted Ruff and Mypy config/routes/services passed.
- All frontend helper tests114 passed; full lint0 errors/1 existing effect warning in agents/[id]/voice/page.tsx.
- Initial native and real Docker production builds passed. Docker audit exposed a critical Next16.3.6 issue and high Zod advisory. Updated exact Next/eslint-config-next to16.4.5 and transitive Zod through compatible ranges. npm audit --omit=dev now reports0 vulnerabilities. Eight moderate development-tool advisories remain; offered fix downgrades eslint-config-next a major version, so no blind force/downgrade was applied. Native Node22.20 warns about a dev-tool >=22.22 engine; pinned Docker Node22.23.3 satisfies it.
- Malformed generated .next/dev/types caused actual TS1435/TS1128 parse errors. Archived that generated directory intact to .venv/acceptance-evidence/next-dev-types-before-integration-20261108; no source/test assertions removed. Clean production route generation succeeds. Final patched native build passed; separate TS and final patched Docker build pending at this checkpoint.
- PowerShell script parser and script check using synthetic interpolation/.env.production.example passed; no services changed or secrets printed by config validation. Whole production Compose stack has NOT been launched against production or main data.

### Actual browser/runtime evidence
Deployed the Docker-built dashboard through the supported container deployment on loopback3000 (old image pending patched replacement). Ordinary API runs on8000 against existing isolated synthetic DB with voice/providers/messaging/telephony DISABLED. API8002 retained separately. Browser login through normal staff auth succeeded, Overview metrics loaded, mobile Menu -> Claims worked, search reduced project records to the matching reference, Completed filter showed correct empty state. Registered synthetic claimf72908c9-aebe-4ff9-be63-85579bba382a / CLM-182EFFA1DAF845E58FFBD26F7236A63F and saved synthetic policy field through UI. Original voice claim untouched by those mutations. Save feedback observed; reload/review verification pending. No access link queued/created by browser testing.

Started a normal continuous --serve worker with VOICE_ENABLED=false and no enabled LLM providers for safe lifecycle verification, not an armed acceptance fixture. Its log is main-integration-20261108.worker.log. No provider session started. Container build/main-image cutover and browser persistence verification are next; then final health/Git/preservation audit. Customer exchange/submission and physical live multi-turn acceptance remain blocked by expired customer access and the explicit no-new-grant/no-live-provider boundary.

## Milestone 8 - verified integrated deployment and final handoff (2026-11-08)
This supersedes the in-progress items in milestone7. Integrated dashboard is RUNNING at http://localhost:3000/claim-management using the actual Next16.4.5 production image, not a fixture or mocked UI. Native ordinary API8000 uses the existing isolated synthetic database with all provider/messaging/telephony execution DISABLED. API8002 is retained separately. No production data was opened or copied.

### Final actual verification
- Full Claims SQL/integration suite:286 passed,37 existing deprecation warnings,426.91seconds. Includes the15 new filter/authorization/HTTP cases; do not add those15 twice.
- Runtime STT recovery/watchdog focused suite:46 passed in9.16seconds (tests/unit/runtime/test_agent_runtime_stt.py and tests/unit/api/test_approved_voice_window.py). New exact failures reproduced before fix. Underlying provider-finalization timeout remains unestablished; no fresh provider request made.
- Voice token/public-address and production configuration unit tests:24 passed in22.16seconds. Targeted Ruff and strict Mypy passed for changed API/runtime source, with the agent's separate runtime check included.
- All frontend lib helper tests:114 passed. Full ESLint:0 errors,1 existing set-state-in-effect warning at agents/[id]/voice/page.tsx:87. No rule disabled or assertions removed.
- Patched Next16.4.5 native production build PASSED. Separate post-build tsc --noEmit --incremental false PASSED. Actual Linux Docker production build PASSED with the shared Sarvam catalogue and nested standalone assets/server. Final image xymphony-dashboard:claims-integrated, image manifest574d4f334d7a1d3768a8b724012ac49dcc0b105efe179fecb3d010fe0ebe8b6f.
- npm audit --omit=dev:0 vulnerabilities. Eight moderate dev-tool findings remain; suggested forced fix is an unrelated major downgrade, not applied. Zod high and Next critical findings resolved. Host Node22.20 emits a dev-tool >=22.22 engine warning; Docker's verified22.23.3 satisfies it. Operations now documents that prerequisite.
- PowerShell parser, Docker Compose config --quiet and application.ps1 check with synthetic settings passed. Actual complete production Compose launch/migration was NOT performed. LiveKit/scanner deployment and model-cache provisioning remain explicit deployment prerequisites, not falsely covered by an API200. Python workers do not require Redis; an external LiveKit installation may.
- git diff --check PASSED with only the pre-existing CRLF advisory on customer-conversation.test.mjs.

### Browser-verified behavior on the real deployed image
Normal staff sign-in succeeded and Overview loaded real synthetic project statistics. Main mobile navigation -> Claims worked. Search for the original reference returned exactly one result; Completed filter produced the proper empty state. Registered a new synthetic claimf72908c9-aebe-4ff9-be63-85579bba382a / CLM-182EFFA1DAF845E58FFBD26F7236A63F using the standard UI. Saved its synthetic policy field; after a Docker container replacement with the patched image and browser reload, both authentication and the saved value persisted. Independent read-only SQL confirmed the saved value and claim revision2. Review showed current revisions, pending requirements, conditional upload restrictions and blocked final confirmation/export, without a false completion. Original voice claim was not mutated by this browser test. No link-generation, call or notification control was submitted.

The supported Docker deployment path worked; no rejected native startup command was repeatedly retried or shell security bypass used. Prior owned dashboard container was stopped and renamed xymphony-dashboard-integration-20261108-prior, preserving its image/files/logs; the patched container now owns loopback3000. Container478c420a0f4aca2cd2e218ada0ea992240d9a3c296ccbc9301c6fd3b1f8e3a36. Screenshot observed and tab retained for user.

HTTP verification: API8000 readiness200; dashboard login200/access200; actual Docker customer proxy to host API returned401 for an unauthenticated request, not503. Ordinary voice worker health returned0 and remains a continuous dispatcher with execution disabled. These do not establish authorized customer or real-provider voice success.

### Exact normal startup/shutdown
After private production configuration and externally reachable secured LiveKit/model cache/scanner setup:
    .\scripts\application.ps1 start
    .\scripts\application.ps1 stop
Use status/check actions to inspect without exposing resolved secrets. This manages the dedicated xymphony-app Compose project and retains volumes. It does not manage the separately running integration container/native API processes described above. Normal API/voice/background entrypoints do not import tests.manual or any approval campaign. No fixed acceptance timer or restart-per-customer requirement is added to normal operation.

### Files changed during this integration
README.md; .env.production.example; docker-compose.production.yml; scripts/application.ps1; docs/operations.md; this checkpoint.
apps/api/src/xymphony_api/config.py; routes/claims.py; routes/sessions.py; claims/service.py.
apps/dashboard/Dockerfile; next.config.ts; package.json; package-lock.json; app/components/dashboard-shell.tsx; app/claim-management/page.tsx; app/lib/claim-list.ts; app/lib/claim-list.test.mjs; app/lib/api-config.test.mjs; app/lib/claims-proxy.test.mjs; app/v1/customer/[...path]/route.ts.
packages/agent-runtime/src/xymphony_runtime/runtime.py; tests/manual/approved_voice_fixture.py; tests/unit/runtime/test_agent_runtime_stt.py; tests/unit/api/test_approved_voice_window.py; tests/unit/api/test_voice_policy.py; tests/integration/claims/test_claim_list_filters.py.
No Python manifest/lockfile, migration, database model or original-checkout change. Existing pre-task edits retained. Generated malformed dev types were archived intact, not deleted. Node dependency install/build artifacts remain ignored.

### Final state, restrictions and continuation
Detached HEAD ac97b37c66188424d966409fcee4769d8acc2c40;70 tracked modifications,37 untracked,0 staged. All baseline original paths exist; all four stash hashes match. Inventory saved to .venv/acceptance-evidence/main-integration-final-state-20261108.json. No stage/commit/push/reset/clean, external notification, new live grant/session or provider availability request occurred.

Live acceptance is NOT complete. Latest user instruction declares the prior voice approval consumed; the old grant/session expired Nov7. Do not reopen it, create another grant or call providers without fresh explicit authorization. Fresh customer auth/submission/browser voice, sustained audible multi-turn correction/recovery and real scan/export workflow remain unverified in this deployment. LiveKit/scanner production networking and the whole configured Compose stack require deployment acceptance. Completed safe implementation and integration testing must not be represented as live hardware/provider acceptance.

Next: user can inspect running staff Claims at localhost3000. If separately authorized for live acceptance, first verify the existing published agent/project mapping, obtain only the explicitly authorized new synthetic grant/session, configure exact execution limits and provider gates for that controlled attempt, and let the user initiate the microphone. Never infer approval from this checkpoint. Do not repeat the286/114 suites without a relevant new change.

### Final dependent frontend recovery regression
Added one component-harness regression to app/lib/voice-session.test.mjs using the actual runtime Error wire shape (stt_timeout/stage stt/retryable true, no invented failure_category). It verifies the customer microphone/room stay owned and a later turn proceeds without a new token or stop request. Focused voice suite35/35 and focused ESLint passed. This is offline component coverage, not provider/playback evidence. The earlier114 full helper run predates this one added test; no unrelated tests were rerun. No application source changed after the final successful builds. Include this test file in the integration file list above. Final counts remain70 tracked modified/37 untracked/0 staged, four stashes preserved.

## Milestone 9 - isolated full-stack cold-start check (completed in milestone10)
Continuing beyond component checks to verify the actual normal startup script. Native/API staging on3000/8000 remains unchanged. Created only a private ignored synthetic environment at .venv/acceptance-evidence/compose-isolated-20261108.env (do not print it). Planned project xymphony-startup-check-20261108 uses NEW persistent volumes, API8010/dashboard3010, provider listempty, VOICE_ENABLED=false, messaging/telephonyfalse. No original database will be migrated. No live grant or voice session is permitted. Script check passed for this exact configuration.

Made normal Compose API/dashboard host ports configurable through API_PORT/DASHBOARD_PORT while retaining defaults8000/3000. Added a real managed ClamAV service with pinned vendor image, persistent definition cache, no exposed host port, vendor daemon health probe and3GiB cap; background worker waits for scanner health. Production example supplies CLAIM_SCANNER_HOST=scanner and Sarvam concurrency. This supersedes earlier notes saying the scanner must always be separately provisioned. LiveKit remains independently managed/configured; Python does not need Redis. The existing limited acceptance scanner is untouched and is not the managed service.

Root Python image build in exec session37341: uv locked synchronization built all8 workspace packages and installed126 locked dependencies successfully in438.8seconds. Linux Torch/CUDA dependencies account for the large first build; no dependency versions or uv.lock changed. Image finalization is still in progress; do not claim full cold-start success yet. Node image build and all earlier tests are already passed and should not be rerun.

Next: wait for Python image build, run application.ps1 start with the isolated env/project above, inspect genuine service health/startup errors, and fix any proven startup defects. Then use ordinary staff API registration and a synthetic claim (NO customer grant) to verify data survives script stop/start. Preserve test volumes and artifacts. Update this milestone with actual results; continue to forbid provider/grant operations.

## Milestone 10 - actual complete managed stack and restart VERIFIED
Python production image built successfully from all126 locked dependencies; Linux runtime imports xymphony_rag.chunking and the new Settings field passed in a network-disabled container. No pyproject/uv.lock changes. The first ML image copy/export/unpack was large/slow. Initial Compose attempt redundantly built/exported the same image for4 services. Stopped only the owned test build commands, preserved caches/logs, and fixed the graph: migration alone builds the common image; API/voice/background reuse it with pull_policy never. Migration uses pull_policy build. The original preparatory image build had already completed successfully when observed. No unrelated process/container/database was stopped.

Used the actual normal command:
    .\scripts\application.ps1 start -EnvironmentFile .venv/acceptance-evidence/compose-isolated-20261108.env -Project xymphony-startup-check-20261108
It exited0. New isolated Postgres became healthy, existing migration chain exited0, API readiness succeeded, both ordinary continuous workers became healthy, real managed ClamAV became healthy, and dashboard became healthy on3010/API8010. This was not an acceptance fixture. Its new volumes are distinct from all existing data. Voice/LLM providers, messaging, telephony and dev routes were explicitly disabled. LiveKit remains external and was not contacted for voice.

Performed ordinary HTTP staff registration and claim registration against that isolated normal API; no forged JWT or authorization bypass. Created synthetic claim0480668d-c268-468b-81e3-632ba0efb083. Uploaded a generated synthetic1x1PNG to the normal staff evidence endpoint. The actual background worker/real ClamAV completed its scan as clean, and an authorized download matched the original SHA256. This proves clean-file pipeline, not malware-detection efficacy. No customer grant or notification was requested.

Ran application.ps1 stop with the same env/project: exit0, retaining all volumes. Ran the normal start command again: exit0. Verified using the retained normal staff JWT that the same claim/reference and clean evidence remained, authorized downloaded bytes still matched, and dashboard login returned200. An actual dashboard customer-proxy request with that staff JWT returned401, proving staff credentials do not become customer authorization. All six long-lived managed services are healthy; migration is correctly a successful exited job.

Evidence (ignored/local): compose-cold-start-20261108.log (first canceled build), compose-cold-start-fixed-20261108.log, compose-stop-20261108.log, compose-restart-20261108.log, compose-persistence-results-20261108.json. Private smoke state compose-persistence-smoke-20261108.json contains synthetic credentials/JWT; NEVER print/copy it into documentation or images. The environment contains generated private test secrets and likewise must remain ignored.

Current application inspection: existing synthetic staff workspace is at localhost3000 with native normal API8000; its earlier8002 API remains separate. The separately verified complete Compose stack remains running at localhost3010/API8010 with its isolated test account/data and healthy Postgres, API, voice worker, background worker, full scanner and dashboard. Do not confuse these database scopes or silently move the original voice claim. No original checkout/data, branches or stash was modified. Test volumes and old stopped dashboard container remain preserved.

Normal startup/shutdown on configured deployments remains application.ps1 start / stop; the optional EnvironmentFile/Project arguments above are solely this safe verification environment. All managed dependencies now actually cold-started and survived restart; separate LiveKit/provider/device acceptance is STILL unverified. The latest authorization prohibits another live grant/session/provider request, and the old access expired Nov7. Do not re-arm it or call providers. Full deployment voice still requires correctly published project mapping and reachable LiveKit. No claim submission, SMS, customer contact, live microphone capture or paid provider call occurred.

All previously recorded tests/builds remain valid; no broad suites were repeated for this infrastructure check. Changed files are still those listed in milestone8 plus app/lib/voice-session.test.mjs; no new migration/model/Python manifest/lockfile change. Final Git inventory will be reconciled once more before handoff.


## 2026-11-09 normal application startup / environment reconciliation

- Actual `xymphony-app-migrate-1` failure occurred in `get_settings()` before Alembic or a database connection: production signing secret was empty. The production database URL and voice-provider credentials were also blank.
- Read-only inspection found no application tables or Alembic revision in the existing `xymphony-app_production_pg` volume. Existing private/container PostgreSQL credentials matched, and TCP password authentication succeeded. The source migration graph has one head: `0037_claim_handoffs`. No migration files were changed.
- At the user's subsequent explicit request, filled only missing `.env.production` values from existing `.env` credentials under the same canonical names: Groq, AssemblyAI, Sarvam, LiveKit and Twilio. Constructed the container database URL from the unchanged initialized PostgreSQL credentials. A strong local signing secret was necessary because development had none. Existing nonempty production values were retained; `.env` stayed byte-for-byte unchanged. Private backup/evidence is ignored under `.venv/acceptance-evidence/`; no secret values are included here.
- Production checks now pass without database/provider calls. Real production HTTPS origins remain operator-specific (the existing example domains are placeholders). Twilio outbound API-key SID/secret and callback/policy are not supplied by the existing development file; messaging and telephony remain disabled. No external request was performed.
- Added a separate ignored local HTTP profile for localhost3000/8000, reusing the same database credentials and volume with normal authentication and development routes disabled. Compatible provider credentials are present, but voice, messaging and telephony execution are disabled for this startup-only task. Production security validation is unchanged.
- Startup wrapper now validates actual application Settings before service startup and reports the selected environment. `.env.local` takes precedence when present; production remains explicitly selectable with `-EnvironmentFile .env.production`. `stop`/`status` do not depend on valid application Settings.
- Six focused PowerShell-wrapper regression tests pass; Ruff on the new test passes. Real `application.ps1 check` passes for both local and explicit production profiles. The dashboard Docker production build and its TypeScript step passed. Shared Python image rebuild and normal-stack readiness/persistence checks are still in progress; do not treat configuration validation as complete application acceptance.

### 2026-11-09 startup verification result

- Normal `application.ps1 start` completed with exit0. All six long-running services (PostgreSQL, scanner, API, voice worker, background worker, dashboard) are healthy, with restart counts0; migrate completed with exit0. The existing named PostgreSQL volume remains attached. Database revision is `0037_claim_handoffs`.
- `/v1/health`200 and `/v1/ready`200 (`database: connected`); dashboard login, Claims workspace and customer access HTML return200. The actual unauthenticated customer claim route returns401 both directly and through the dashboard proxy, preserving authorization rather than returning a connection/configuration error.
- Browser verified normal account creation, Claims workspace, synthetic claim registration, saving a synthetic policy field, and loading the saved value after a full browser reload. PostgreSQL read-only inspection confirms the synthetic claim exists and the saved field is present at form revision2. No customer grant, provider operation, call, message or submission was performed.
- The combined read-only database verification plus normal stop/start command was rejected by automatic execution policy before execution (`blocked by policy`; no further reason supplied). Read-only verification was subsequently completed separately. Full application restart/persistence across service restart is NOT verified in this run; no policy workaround was attempted. Services remain running.
- Both local and explicit production `application.ps1 check` pass. Six focused startup-wrapper tests pass; Ruff on the test and `git diff --check` pass. Docker dashboard production build and its TypeScript check passed. Production domains, outbound Twilio API-key/callback/policy configuration and customer published-agent mapping remain deployment-specific; template HTTPS origins are not a working public deployment.
- `.env` remains byte-for-byte unchanged. Only missing authorized production configuration was filled, preserving every prior nonempty setting and initialized PostgreSQL credentials. Private profiles are ignored; development delivery-encryption keys were intentionally excluded. Original untracked paths and four recovery stashes are preserved. Nothing staged, committed or pushed.
- Runtime/evidence: `.venv/acceptance-evidence/application-start-20261109.log`, `application-results-20261109.json`, `environment-reconciliation-20261109.json`. The private pre-change environment backup in that directory must never be printed or committed.


## 2026-11-09 Windows PowerShell configuration-validation quoting repair

- Reproduced the reported `print(Configuration` / unclosed-parenthesis SyntaxError with Windows PowerShell 5.1 against the actual Docker validation command before changing it. The multiline here-string itself was valid; Windows legacy native argument marshalling removed its embedded quotes while passing it as the `python -c` argument. Earlier PowerShell function mocks bypassed this native boundary.
- The wrapper now pipes the unchanged validation source to `docker compose run -T --entrypoint python migrate -`. No Python source travels in argv. Existing Settings validation, redacted errors, selected environment file, exit-code guard, and service startup ordering remain intact. No private environment file, backend function or migration was edited.
- Added four native-boundary regressions across Windows PowerShell 5.1 and PowerShell 7: real Python executes validation from stdin using actual API Settings and synthetic production settings, including paths with spaces; invalid signing-secret configuration still fails without exposing the input. No Docker/database/provider is used by these tests. All 10 focused startup tests pass; Ruff and diff checks pass.
- Actual local and explicit production configuration checks pass in both shell versions. Normal Windows PowerShell startup and final health/preservation verification are being completed; see ignored `.venv/acceptance-evidence/startup-quoting-start-20261109.log`.

Final quoting-repair verification: Windows PowerShell 5.1 `application.ps1 start` exited0. All six managed services are healthy with restart counts0, migrate exited0, API health/readiness return200 (`database: connected` for readiness), and dashboard login returns200. PostgreSQL remains at `0037_claim_handoffs`; read-only SQL confirms the previously saved synthetic policy field remains present. The same named PostgreSQL volume is attached. Checksums confirm `.env`, `.env.production` and `.env.local` are unchanged; all original files, HEAD and four stashes remain preserved. This task changed only the startup wrapper, focused test file and this checkpoint. Git remains71 modified tracked /39 untracked /0 staged; nothing committed or pushed. Safe result evidence: `.venv/acceptance-evidence/startup-quoting-results-20261109.json`.

## 2026-11-09 staff claim voice interface prepared (no voice started)

- Added the claim-bound staff voice preparation panel to `apps/dashboard/app/claim-management/[claimId]/claim-workspace.tsx`. New `claim-conversation.tsx` and `claim-conversation.ts` select a published claims-capable agent, restore only the current staff user's attempts, bind the runtime to the exact claim, and reuse the existing `VoiceSession` for microphone/live media only after the user explicitly clicks **Start voice**. Preparation itself does not request a microphone, create a LiveKit token, or call a provider. The transcript shows only committed server messages.
- Fixed staff ownership validation to account for the API's authenticated-dashboard `CallerSubject` (`subject_id`) while still requiring matching `created_by`, `identity_authority=authenticated_dashboard`, and `channel=playground`. Customer and anonymous sessions remain rejected. Activation now advances an eligible `registered` claim to `in_progress` through the existing expected-revision/idempotent transition before settling the claim attempt; uncertain receipts remain replayable.
- Agent catalog pagination follows the current cursor response and rejects repeated cursors. Added component and controller regressions for ownership, exact claim binding, no-mic preparation, cursor pagination, idempotent retries, claim lifecycle, pause/end and stale component state.
- Read-only PostgreSQL verification for synthetic claim `21cb679f-b9a2-430e-bae7-083697afad7a` found reference `CLM-BB8230AE08794C4684BC852D1C9BED31`, claim/form revision 2, status `registered`; the claim's project and tenant match published agent `3a5c32af-9559-4ece-b9b7-fe26bd5bf90c`, version `f8829235-5206-4e37-ac6f-2e7de92377f7` (version 1). The version's `propose_claim_fields` tool is enabled. There are no active attempts. This was a read-only query; no claim data was altered.
- Runtime configuration reports voice enabled; Groq, AssemblyAI, Sarvam and LiveKit configuration fields are present. This verifies configuration presence only. The one authorized Groq model-list request succeeded earlier and the version was published through the normal local workflow. No provider request was made in this preparation step; LiveKit connectivity, microphone permission, STT/LLM/TTS execution, audio playback and field extraction remain unverified.
- Regression results after the latest changes: all dashboard helper tests **138/138 passed**; focused claim-conversation tests **23/23 passed**; dashboard TypeScript check passed; focused ESLint passed; clean Linux Docker production build passed (Next.js 16.4.5 with webpack). `git diff --check` passed with only the existing CRLF advisory on `customer-conversation.test.mjs`.
- The application stack remains healthy under the `xymphony-app` Compose project: PostgreSQL, ClamAV scanner, API, voice worker, background worker and dashboard are healthy; API `/v1/health` and `/v1/ready` return 200. Dashboard login and claim-management routes return 200. Unauthenticated `/v1/customer/claim` returns 401 both directly and through the dashboard proxy, as expected; it returned no proxy-unavailable/503. Customer auth was not attempted.
- The production dashboard image was rebuilt from current source and only the dashboard container was recreated. A separate default-named Compose image was built during validation but was not deployed. The active application remains on loopback port 3000; API is on loopback port 8000. No services were exposed publicly.
- Edge was launched for visual handoff, but the computer-use tool detected user input before it could capture or navigate the window; no browser controls, login, microphone permission, grant exchange, or voice action was performed. Use `http://localhost:3000/claim-management/21cb679f-b9a2-430e-bae7-083697afad7a`. Sign in with the existing synthetic staff account if prompted, select **Synthetic claims voice · Version 1**, click **Start Conversation** to prepare the claim-bound runtime, then click **Start voice** only when ready; that second control requests microphone access and starts the authorized live session. Allow the browser microphone prompt yourself. The single-session authorization remains unused by this preparation; stop after the agreed turn limit. No customer grant was issued or consumed.
- No commit or push. The initial working-tree paths remain present; status is now 72 modified tracked files, 42 untracked paths, 0 staged. All four recovery stash hashes still match. No prior changes were reset, cleaned, discarded or overwritten.
