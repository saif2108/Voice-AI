# Xymphony Voice — voice reliability and customer intake handoff
Date: 2026-10-26. Scope: the master implementation mission, offline only.

Finalized: 2026-10-28 after resuming the preserved checkpoint. The original pending
files and environment fingerprint were intact. Final review also found and repaired
the customer-entry Strict Mode loading race described in D; no live action was taken.

## A. Executive summary

Implemented an integrated increment on the existing claims, secure-link, notification,
LiveKit, runtime, provider-admission, form and review architecture. No parallel claim
store, customer identity system, messaging prototype or simulated production voice UI
was introduced.

The mocked customer journey passes through real HTTP, PostgreSQL, AgentRuntime,
claim-tool validation, conversation persistence, customer corrections, review and
durable explicit intake submission. The SMS provider and transport/provider boundaries
are mocked in tests. This is not evidence of live SMS delivery or live voice quality.

No microphone, live voice session, AssemblyAI/Groq/Sarvam/Twilio operation, public
exposure, normal-development/acceptance record mutation, commit or push was initiated.
The environment file remains byte-for-byte unchanged. Existing provider/voice profiles
and previously published versions were not changed.

Readiness: implementation complete with the blockers in J. M1–M10 live acceptance
remains incomplete; M11 and unrelated later-roadmap work remain deferred.

## B. Repository starting state and ownership

- Repository: C:/Users/mdsai/OneDrive/Desktop/Xymphony voice/Xymphony-Voice.
- Branch and HEAD: main, d4670d8559d851775c77f07815217d09274a6f81.
- The starting tree was already dirty: 56 individual tracked modifications/untracked
  files, plus an unchanged environment-file fingerprint recorded for preservation.
- Inspected local worktrees, branches, recent history, source, documentation and the
  existing test conventions. No checkout, fetch, merge, reset, stash or branch change.
- The available Person 2 claims ref points to 09749fa; committed claims integration
  already exists on main. The user explicitly confirmed “No active uncommitted frontend
  work” before the customer frontend was extended. Frontend rows in F are integration
  edits against those existing components, not replacements of a partner prototype.
- All starting pending files still exist. Only the intentional extensions in F and
  the acceptance-guide link were added to the prior checkpoint; unrelated pending work
  was preserved.
- The 2026-10-26 process inspection found PostgreSQL listeners on port 5433 and no API/dashboard
  listener on 8000/3000. This mission did not launch or restart application services.
  It did not verify their live health or the effective environment of a running worker.

## C. Workstream A — reliability

### Lifecycle

The prior adapter could skip close after a sender-join error and could block an error
path on a full transcript queue. It also cleared the SDK handle before close succeeded.
These were confirmed code-path defects; they do not prove the historical account error
was a leaked provider connection.

The adapter now monitors sender and transcript-reader tasks together. Sender errors and
token cancellation wake the consumer without a blocking queue write. Teardown attempts
socket close in a finally path even if sender cleanup fails.

One independently owned cleanup task manages a session. Caller waits have a deadline;
repeated cancellation is deferred only for teardown and is re-raised. A timeout does
not mean the socket is closed. Timed-out/failed cleanup retains its task and handle,
observes eventual exceptions, and quarantines the provider instance. A replacement
instance in the same configured account scope must settle the old cleanup before
opening another stream. Shutdown cancels active owners and drains managed cleanup.

The existing finite concurrency lease is retained when close is unconfirmed. This is
a conservative lease, not proof the remote socket exists. It expires after the existing
provider deadline plus 30 seconds if the process dies. Cross-process process death,
vendor expiry and externally opened connections cannot be proved from local counters.

SDK inspection used the installed AssemblyAI 1.5.4 implementation. A returned
disconnect alone is insufficient: the adapter checks the SDK transport handle's
close_code, distinguishes local closure from a vendor Termination acknowledgement,
and fails closed if the expected SDK handle is unavailable. No SDK upgrade or lockfile
change. SDK upgrades require rerunning these compatibility/fault tests.

Media teardown now disconnects transport even when runtime stop fails. Worker cleanup
uses the existing assignment fence and exact-room comparison without requiring
revoked customer execution authority; it cannot clean up a newer worker's room.

### Starts versus concurrency

- ASSEMBLYAI_SESSION_STARTS_PER_MINUTE defaults to 5.
- ASSEMBLYAI_SESSION_START_SCOPE defaults to server. All processes sharing the account
  must use the same scope and database; never split it by region, worker or user.
  The default conservatively combines configured credentials, so rotation does not
  refund the start budget. Separate scopes require verified independent accounts.
- Production composition injects PostgreSQL admission immediately before SDK connect.
  Advisory locking serializes reservations across connections/processes. A distinct
  provider_slots namespace retains each start reservation for 60 seconds.
- Failed attempts conservatively consume a reservation. Closing a stream does not
  release it. An exhausted budget fails recoverably with a typed category and retry
  delay; it does not queue speech indefinitely or retry the provider.
- Standalone adapter fallback is process-local only. It is not a substitute for the
  shared production admission wrapper.
- The current adapter reuses one healthy SDK streaming connection for successive
  turns in the same runtime conversation when runtime, model and language match.
  Reuse occurs only after the prior finalized turn is drained and the SDK session
  remains healthy. A new connection is required after an error/cancellation/close,
  shutdown, or runtime/model/language binding change. The shared five-starts/minute
  admission applies to new connections, not each utterance. Cancellation cleanup
  is awaited; an unconfirmed close is quarantined and blocks a same-account
  reconnect until cleanup is resolved. Offline tests cover these paths; a fresh
  connection still consumes a start reservation.
- Five starts/minute is not asserted to be the simultaneous-connection allowance.
  External clients sharing the vendor account are outside the local ledger.

### Errors and observability

Existing Error events now optionally carry failure_category and retry_after_seconds.
Classification distinguishes explicit session-start-rate wording, explicit concurrent
capacity wording, generic rate limiting, authentication, invalid configuration, network,
timeout, overload, evidenced provider failure and unknown failures. Generic 429/1008
is not relabeled as confirmed concurrent capacity. Unknown models fail locally rather
than silently switching speech models.

Content-free lifecycle events distinguish admission, attempt, transport connection,
vendor Begin, termination request/acknowledgement, closure attempt/local confirmation,
uncertainty, cleanup failure/timeout and cancellation. Session/turn/connection IDs,
a hash of the vendor session ID, validated model and duration can be correlated.
No transcript, audio, credential, vendor payload or message body is logged by these events.

Prometheus counters and process-local managed-operation/pending-cleanup gauges use the
existing metrics surface. Recent start reservations are separated from concurrency
leases. None of these metrics is a vendor account active-connection counter.
AssemblyAI lifecycle counters are process-local too: connection attempts/reuse,
provider session establishment, termination acknowledgement, locally confirmed
close, cleanup failure/uncertainty and pending cleanup can be correlated by the
sanitized runtime/turn/connection identifiers. They cannot prove remote account
capacity or closure when the provider did not confirm it.

Existing echo/noise settings, VAD thresholds, ordered playout, Sarvam speaker, pace and
pronunciation behavior were preserved. Acoustic echo, intelligibility and interruption
latency require a separately authorized real test.

## D. Workstream B — integrated customer intake

Reused existing claim registration and canonical E.164 validation, staff authorization,
claim/project scoping, opaque hashed access grants, atomic single-use token exchange,
HttpOnly cookie authentication, CSRF, Origin/context checks and metadata SSE.

Reused the existing server-side Twilio messaging abstraction, encrypted token outbox,
configured sender/destination/country/budget policies, idempotent commands, bounded
dispatch/reconciliation and signed callback processing. No WhatsApp implementation
was added. Provider acceptance still does not mean delivery.

Customer browser voice now uses the existing shared VoiceSession and server-owned
LiveKit rooms. The customer submits only a connection operation UUID, never an
authorizing project, agent, version or runtime ID. An operator-selected immutable
published version is configured per project using CUSTOMER_VOICE_VERSIONS, a JSON
map of project UUID to published agent-version UUID. The version must belong to that
project and approve propose_claim_fields. No default arbitrary-agent selection.

Start Claim is intentional; there is no microphone request on page load. A synchronous
start guard prevents double-click races. API preparation and claim-attempt binding are
transactional, and runtime creation IDs are namespaced by customer principal. Saved
sessions/messages are restored from the backend. A rotated authorized link can recover
an expired/revoked owner on the same claim, appending an ownership receipt and fencing
the old room. It cannot take over another still-valid owner.

The entry loader now replaces aborted requests during React Strict Mode effect replay,
retains single-flight behavior for active requests, and rejects stale completions.
Previously, replay could abort the first load while its replacement was skipped,
leaving the loading screen stuck. Tests exercise the actual entry component's replay,
expired-access cleanup and restored terminal-session controls without starting media.

Pause stops local capture/playback and pauses only the matching server room. Resume
reuses the bound runtime with a new connection identity. Natural interruption uses
the existing runtime turn cancellation/output fence. End stops local tracks, ends
the runtime/claim attempt, and waits for worker settlement before opening review.
Waiting is bounded; a failed end retains the connection operation for recovery.
Ending never submits or confirms a claim.

The runtime may persist one validated atomic batch of extracted customer answers
through `propose_claim_fields` before asking for the next answer. These values are
proposals only: they remain unconfirmed, create no customer attestation or operator
confirmation, and cannot submit the claim. The normal customer form remains the
correction and attestation path. Browser runtimes do not expose the telephone-only
`request_human_assistance` tool; the page states that browser voice cannot connect a
human and offers the claim form as the alternative. Telephone handoff behavior is
unchanged.

When an authorized customer starts a subsequent runtime, its server-built context
contains at most the latest 12 committed user/assistant messages (800 characters per
message and 6,000 historical characters total) from up to 8 earlier runtime sessions
issued to that exact customer session, claim and project. The persisted form snapshot
is always current and authoritative; history is JSON-encoded untrusted conversation
data. A recovery receipt from a different customer session does not transfer the old
transcript. The customer-facing transcript endpoint uses the same customer-session
scope. No schema migration or customer-supplied claim/project selector is involved.

The existing live form consumes typed ClaimChanged metadata then refetches canonical
state; it never parses prose into authoritative fields. Existing field revisions,
provenance, confirmation rules and dirty-draft conflict resolution remain in force.
An older agent proposal cannot overwrite a later customer correction.

Explicit submit validates customer authority, CSRF/context, accuracy authorization,
required fields/evidence, current claim/form revisions and snapshot digest, ended
attempts and worker settlement. It atomically confirms the reviewed snapshot and writes
a durable intake_submission receipt/event. Different retry keys resolve to the same
submitted snapshot. Field corrections and customer uploads become read-only afterwards.
Staff can see submission metadata and continue authorized review; subsequent staff
changes do not rewrite the immutable submitted snapshot.

“Submitted” here means submitted to the platform's claims-review workflow. It does not
mean filed with an insurer or accepted for coverage. Existing required operator_review
rules were not weakened to create a fully self-service illusion.

## E. Actual API and event contracts

Existing staff prefix: /v1/projects/{project_id}/claims.
Existing customer prefix: /v1/customer; browser uses the existing same-origin proxy.
All mutations are transactional through the existing database dependency.

| Operation | Contract / authorization / replay behavior |
|---|---|
| Register claim | Existing POST staff prefix; staff JWT/RBAC; registration schema, canonical phone and Idempotency-Key. No voice/call/SMS implied. |
| Secure link/SMS | Existing POST {claim}/access-links or {grant}/resend; staff scope, current claim revision, channel sms, reason/consent, Idempotency-Key; opaque grant plus queued notification metadata, not a plaintext token response. |
| Delivery status | Existing notification GETs and signed Twilio callback; correlated attempts, monotonic/idempotent state; invalid signatures rejected. |
| Exchange | Existing POST /v1/customer/access/exchange with token in body; allowed Origin, rate admission, row lock, one consumption; hashed session/CSRF secrets and HttpOnly session cookie. |
| Customer snapshot/events | Existing GET /claim and /claim/events; claim-bound cookie, sequence/watermark resync; no staff fallback. |
| Start/reconnect voice | POST /claim/voice-token with connection_id UUID; cookie, CSRF, Origin, X-Claim-Context; voice gate and LiveKit configuration checked before creating data; server version selection and atomic existing-session reuse. Returns short-lived credentials plus session_id, no-cache. |
| Voice status | GET /claim/voice; cookie/rate admission; session_id/status/settled, or recovery_required without another owner's history. No provider probe. |
| Saved voice messages | GET /claim/voice/messages; cookie/claim scope; at most 200 persisted user/assistant text messages, no tool/provider secrets. |
| Pause | POST /claim/voice-stop with room_name; cookie/CSRF/context; stale room cannot pause a newer connection. Same lifecycle semantics as the staff session service. |
| End | POST /claim/voice-end with expected room_name (null only when already disconnected/paused); scope/fence checks; returns review or settling. Terminal replay is harmless. No submission side effect. |
| Correct/attest | Existing field PATCH/not-applicable/attestation routes; typed values and expected form/field revisions; Idempotency-Key; dirty/stale conflict is 409, not a silent overwrite. |
| Review/accuracy | Existing GET /claim/final-review and POST /claim/confirm; current revision/digest, required confirmation rules and persisted immutable snapshot. Now also exposes submission and worker-settlement blockers. |
| Explicit intake submit | POST /claim/submit; Idempotency-Key, expected_claim_revision, expected_form_revision, snapshot_digest, text_version final-intake-accuracy-v1 and authorize_submission true; cookie/CSRF/Origin/context; no insurer request. Returns committed submission_id/state/digest/time/destination. |

Customer write/read/IP admission retains the existing configured limits (default 30
principal requests/minute and 300 IP requests/minute, with separate endpoint purposes).
Voice connection admission additionally uses the existing provider concurrency/cooldown
and new rolling start budget. No rate limit was raised to make a test pass.

Important recoverable codes include livekit_not_configured, customer_voice_unavailable,
intake_owned_elsewhere, intake_ended, voice_connection_owned/expired,
stale_voice_connection, claim_runtime_bound, claim_revision_conflict,
claim_attempt_active, claim_voice_settling, intake_submitted and customer_access_invalid.
Existing sanitized validation/authorization errors remain unchanged.

ClaimChanged event_contract_version 1 remains authoritative metadata: event ID,
claim ID, claim/form revisions, stream sequence, category and field revision/status
metadata. New categories: browser_intake_recovered, browser_intake_ended,
intake_submitted. Values are loaded through the authorized snapshot. Voice notices
retain existing session/turn/sequence/assignment fences. No duplicate event/state machine.

## F. File manifest — changes made in this mission

All paths are relative to the repository above. A/B indicate acceptance criteria and
backend/runtime/provider ownership. Frontend work was explicitly cleared with the user.
This table separates this mission from the many pre-existing pending files.

| File | Purpose / criterion |
|---|---|
| apps/api/src/xymphony_api/claims/intake.py | B — scoped session preparation/recovery, ownership receipts, settlement checks and idempotent intake submission. |
| apps/api/src/xymphony_api/claims/access_config.py | B — server-selected published voice version per project; clients cannot select it. |
| apps/api/src/xymphony_api/claims/customer_access.py | B — submitted customer intake becomes read-only; preserve existing grants and field semantics. |
| apps/api/src/xymphony_api/claims/review.py | B — expose durable submission/settlement in review and prevent post-submission customer uploads. |
| apps/api/src/xymphony_api/claims/runtime_adapter.py | A/B — validate customer grant authority in the existing claim tool boundary. |
| apps/api/src/xymphony_api/config.py | A — conservative configurable rolling-start budget and shared account scope. |
| apps/api/src/xymphony_api/logging.py | A — allow only bounded lifecycle model/hash/retry metadata through the existing formatter. |
| apps/api/src/xymphony_api/metrics_state.py | A — export process-local lifecycle counters and managed-operation/cleanup gauges. |
| apps/api/src/xymphony_api/provider_admission.py | A — atomic PostgreSQL start reservations, credential-rotation-safe scope and uncertain-close lease retention. |
| apps/api/src/xymphony_api/routes/claim_review.py | B — explicit customer-authorized submit operation, retaining the existing confirmation API. |
| apps/api/src/xymphony_api/routes/customer_claims.py | B — cookie/CSRF/context-bound voice token, status, messages, pause and end endpoints. |
| apps/api/src/xymphony_api/routes/metrics.py | A — distinguish recent start reservations from concurrency leases. |
| apps/dashboard/app/claims/components/customer-conversation.tsx | B/frontend — restore saved conversation, render real persisted messages and expose existing shared voice controls. |
| apps/dashboard/app/claims/components/claim-form.tsx | B/frontend — embed customer conversation; mount polling review only when its tab is open. |
| apps/dashboard/app/claims/components/final-review.tsx | B/frontend — explicit submission/loading/result UI and staff visibility of submitted snapshots. |
| apps/dashboard/app/components/voice-session.tsx | A/B/frontend — customer authentication path, synchronous duplicate-start guard, local-track cleanup, distinct pause/end, bounded server-settlement polling and actionable provider categories. |
| apps/dashboard/app/lib/claims.ts | B/frontend — export existing customer-aware response helper; no new authentication mechanism. |
| apps/dashboard/app/lib/voice-session.test.mjs | A/B tests — real component handlers with mocked SDK; customer capture, duplicate start, end/settlement and error-category regressions. |
| apps/dashboard/app/lib/customer-review.test.mjs | B tests — real review handlers: explicit approval, no optimistic submission and receipt-preserving retry. |
| apps/dashboard/app/lib/customer-conversation.test.mjs | B tests — entry effects under Strict Mode replay, stale completion, expired access and restored terminal sessions. |
| apps/runtime-worker/src/xymphony_runtime_worker/main.py | A/B — customer grant checks in worker guards/watchdog; cleanup retains worker fencing without requiring execution authority. |
| packages/agent-runtime/src/xymphony_runtime/bridge.py | A — propagate safe STT error metadata; disconnect media even when runtime stop fails. |
| packages/agent-runtime/src/xymphony_runtime/dispatch.py | A — optional structured failure category/retry delay in existing Error events. |
| packages/agent-runtime/src/xymphony_runtime/runtime.py | A — correlate STT requests with session/turn and forward typed provider error metadata. |
| packages/contracts/src/xymphony_contracts/events.py | A — optional retry delay on existing ErrorPayload. |
| packages/contracts/src/xymphony_contracts/provider.py | A — backward-compatible normalized error category, status and retry delay. |
| packages/contracts/src/xymphony_contracts/stt.py | A — optional typed session/turn correlation on the existing STT request. |
| packages/providers/src/xymphony_providers/assemblyai_stt.py | A — sender/reader coordination, bounded cancellation-safe cleanup ownership, quarantined handles, account peer fence, SDK closure checks, classification and lifecycle accounting. |
| packages/providers/src/xymphony_providers/registry.py | A — pass the configured start budget to the standalone adapter; preserve provider/model defaults. |
| tests/integration/claims/test_browser_intake.py | A/B tests — eight isolated SQL/HTTP tests, real AgentRuntime/tool persistence, mocked SMS/transport, recovery, stale corrections and concurrent starts/submissions. |
| tests/integration/claims/test_telephony.py | Regression — update the stale expected room-override rejection from 409 to the preserved 422 room_server_owned contract. |
| tests/unit/providers/test_assemblyai_cleanup_faults.py | A tests — deterministic lifecycle faults, cancellation, SDK close uncertainty, account replacement fence, rolling budget and privacy-safe events. |
| tests/unit/providers/test_admission_cancellation.py | A tests — retain finite concurrency lease when close is unconfirmed, preserving existing SQL cancellation regression. |
| tests/unit/providers/test_assemblyai_stt.py | A tests — SDK fake explicitly models the pinned SDK transport handle. |
| tests/unit/providers/test_voice_provider_lifecycle.py | A tests — SDK fake explicitly models the pinned SDK transport handle. |
| tests/unit/runtime/test_runtime_media_bridge.py | A tests — a runtime-stop failure still disconnects media. |
| docs/manual-acceptance/claims-readiness-20261019.md | Documentation — additive dated link; preserves previous acceptance history. |
| docs/manual-acceptance/voice-customer-intake-20261026.md | Documentation — this complete contract/verification/limitations handoff. |

Useful anchors: AssemblyAI transcribe/aclose/close/normalization in assemblyai_stt.py;
ProviderAdmission.reserve_session_start in provider_admission.py; CustomerIntake and
SubmitIntake in claims/intake.py; customer voice routes begin around customer_claims.py:148;
the integrated SQL/runtime journey is test_browser_intake.py:83.

## G. Database changes

No new migration or schema change. Existing claim_sessions, customer operation receipts,
review operation receipts/final snapshots, event streams and provider_slots are reused.
New indexes/tables were not invented solely to mirror existing aggregates.

The claims suite creates uniquely named xymphony_test_claims_* databases using the
existing fixture and applies existing migrations there through 0037_claim_handoffs.
Existing migration/backup tests also exercise their own isolated fixtures; none ran
against an existing development or acceptance database.

Worker reliability tests use the explicitly selected existing isolated regression DB
xymphony_test_voice_reliability_20261022_155346, verified by the fixture at port 5433,
revision 0037_claim_handoffs. Only unique synthetic test records are inserted/updated
there; no truncation/reset/migration/cleanup. Test databases and build artifacts were
retained. Normal development and xymphony_test_acceptance_20261019 were not modified.

## H. Verification

Final broad results and focused follow-ups (overlapping suites must not be added):

The broad Python and worker results were completed on 2026-10-26 and were not rerun
on resume. The 2026-10-28 finalization checks include preservation/secret/diff review,
scoped static checks, the new frontend regression, frontend validation and an updated
offline build. These dates do not imply live acceptance.

| Command/check | Result |
|---|---|
| .venv/Scripts/python.exe -B -m pytest tests/unit -q -p no:cacheprovider --tb=short --show-capture=no | 1,137 passed; existing Starlette/pypdf deprecation warnings. |
| Same pytest options, tests/integration/claims | 225 passed; existing Starlette/Alembic deprecation warnings. Fresh isolated DBs only. |
| Same pytest options, tests/reliability with explicit VOICE_RELIABILITY_TEST_DATABASE_URL | 18 passed; no migrations/truncation. |
| Focused browser-intake + review + lifecycle/admission tests | 63 passed at the review/upload checkpoint. |
| Latest focused browser-intake + lifecycle/admission tests | 31 passed, including account scope, recovery and cross-claim request-ID isolation. |
| Final customer intake HTTP/SQL follow-up | 8 passed after making stale Pause return the actual canonical session state instead of claiming a newer room was paused. |
| Final provider logging/lifecycle follow-up | 38 passed after retaining sanitized status/category observations for stream errors and token cancellation. |
| From apps/dashboard: node --test app/lib/*.test.mjs | 86 passed, 0 failed/skipped. Includes 21 voice-component, 3 review-handler and 3 entry-loader tests. Existing Node module-type warnings. |
| From apps/dashboard: npx tsc --noEmit --incremental false | Passed. |
| From apps/dashboard: npm run lint | 0 errors, 1 pre-existing warning at agents/[id]/voice/page.tsx:88. That file was not edited. |
| .venv/Scripts/python.exe -B -m mypy --no-incremental | Passed, 237 source files. |
| Final scoped mypy, --no-incremental --follow-imports=silent on assemblyai_stt.py and routes/customer_claims.py | Passed, 2 source files. |
| .venv/Scripts/python.exe -B -m ruff check, explicit changed Python-file list | Passed for all changed Python files, including tests. |
| git diff --check | Passed; Git reports normal CRLF conversion notices, not whitespace errors. |
| npm run build -- --webpack in a temporary monorepo-shaped frontend copy | Passed, TypeScript included, 19 static pages. No environment files copied; existing dependencies reused, not installed. Google font fetching used Next's test hook and existing local font bytes. No acoustic or visual appearance claim. |

Build directory retained:
C:\Users\mdsai\AppData\Local\Temp\xymphony-master-monorepo-build-bf597a3974d34faa8dac7d1c99140fcf\apps\dashboard

Offline build used NEXT_TELEMETRY_DISABLED=1 and
NEXT_FONT_GOOGLE_MOCKED_RESPONSES=C:\Users\mdsai\AppData\Local\Temp\xymphony-master-monorepo-build-bf597a3974d34faa8dac7d1c99140fcf\apps\dashboard/font-fixtures.cjs.
The fixture is outside the repository. It affects only build-time font fetching,
not production application/voice code. The first temporary build failed because
the shared Sarvam voice JSON catalogue had not been copied; the corrected monorepo
copy included it and passed. No source workaround was made for that harness issue.

The initial broad claims run had 219 passes and one stale test expectation: 409 for
a client-selected private room. The preserved application safety guard actually
returns 422 room_server_owned. The test now asserts that exact rejection; no guard
was weakened. New fixture-import and SDK-harness failures were corrected before
the passing runs. No failing test was skipped to claim success.

Not run: entire repository test collection, live provider probes, microphone or
acoustic tests, real SMS/callback delivery, phone/device browser acceptance, load/SLO
benchmarks. Component tests use deterministic hooks/SDK/media mocks; they are not
a real Chrome/WebRTC test.

## I. Security and privacy audit

- Staff/customer principals stay separate; customer proxy strips staff credentials.
- A claim URL, phone number, UUID or room name is never sufficient authorization.
- Opaque link/session secrets remain hashed; encrypted outbox material is retained
  only for the existing delivery lifecycle. Neutral SMS bodies contain no claim facts.
- Token exchange remains row-locked and single-use with expiry/revocation/generation.
- Origin, CSRF, claim context and rate checks remain on customer mutations.
- Customer session creation is namespaced; another claim cannot collide via a reused
  client UUID. Worker/session/turn and expected-room fences reject late authority.
- Customer grant expiry/revocation is checked by runtime tooling and worker watchdog.
- Structured proposals retain provenance and revision checks; confirmation and staff
  review are not granted to the LLM or forged by a customer attestation.
- End is distinct from review accuracy and durable submission. Submission has explicit
  authorization, completeness/digest checks, replay protection and an immutable snapshot.
- Submitted customer fields/uploads are read-only; staff review remains separately scoped.
- No reusable customer token in localStorage; fragment-based link entry, no-referrer
  headers and same-origin proxy retained. No raw token/body/phone/transcript in new logs.
- No new provider dependency, secret, public tunnel, disabled gate bypass, mock production
  response, random visualizer or fabricated success path was introduced.

The existing weak-identity property of possession-based customer links is preserved:
a link is authority for one claim, not independent identity proof. This was not
replaced with staff membership or a new unauthenticated customer account system.

## J. Limitations and blockers

1. Live provider readiness is NOT VERIFIED. The historical AssemblyAI capacity error
   is not proven to be a leak; account/vendor traces are still needed. Groq capacity,
   token/day limits and Sarvam live pronunciation/availability were not probed.
2. A healthy AssemblyAI stream is reused across turns within one runtime. The
   shared five-new-starts/minute limit applies only when a new connection is needed;
   it can still block reconnects after failures. Local lifecycle metrics do not
   establish vendor-side concurrent capacity or prove remote closure.
3. RMS activity detection cannot guarantee separation of sustained speaker echo
   from intentional speech. No VAD threshold/voice-profile change was made. Speakers,
   headphones, real interruption timing and pronunciation remain live acceptance.
4. Customer browser voice is fail-closed until an operator configures the project
   mapping in CUSTOMER_VOICE_VERSIONS and performs controlled deployment/startup.
   No mapping or actual published acceptance version was changed by this mission.
5. Twilio trial sender, verified recipient, geographic eligibility, signature callback
   origin and production HTTPS must be verified separately. A queued/accepted message
   is not delivered. Existing queue contents must be reviewed before any send gate
   or worker activation; authorizing one SMS does not authorize draining every job.
6. Existing claim schemas can require operator_review and reviewed evidence. The
   mocked happy path uses real staff review services to satisfy them. A fully
   unassisted customer-only completion policy is not implemented by weakening those
   rules; that policy needs explicit product/schema coordination.
7. Submission means local intake submitted for claims review, not insurer filing.
   Reopening/resubmitting an already submitted intake needs a separate defined business
   policy. Staff edits preserve the previous submitted snapshot and mark it historical.
8. Saved customer voice-message projection is bounded at 200 messages. Full paginated
   long-session history, physical-device responsiveness and real browser accessibility
   acceptance remain future validation.
9. Private SDK transport observation is tested against the installed version and fails
   closed on missing handles. Vendor remote closure can remain unknown after a process
   crash or network partition; local counters cannot establish remote account state.
10. Existing receipt-backed ownership queries are correct for the current schema.
    Before materially higher scale, measure their query plans and retention against
    realistic traffic; no unmeasured production-throughput claim is made.
11. The tool environment did not have API/dashboard services listening at the
    2026-10-26 inspection. Services were intentionally not started, their status was
    not rechecked on 2026-10-28, and current live health is not asserted.

## K. Ordered live acceptance plan — NOT EXECUTED

1. Review the complete dirty checkpoint and this contract with Person 2. Confirm the
   dedicated acceptance DB, immutable published claim-tool version, approved provider
   bindings and project mapping. Keep all external gates off.
2. Use the existing safe launcher without --provider-config for local readiness only;
   inspect API health/readiness, dashboard and worker probes without generation.
   Do not run its migrate action. Check existing processes before starting anything.
3. Inspect application-owned start reservations/unknown-cleanup events and the provider
   dashboard without generating traffic. Confirm a clear account window, actual
   simultaneous capacity and absence of other clients. Do not bypass cooldowns.
4. Obtain separate bounded live-voice authorization. Enable only browser voice in the
   explicitly controlled API/voice-worker processes; keep telephony, messaging, media,
   recording/STT-upload and handoff off. Reuse the authorized provider/voice profile.
5. Before any SMS, obtain separate authorization for one specific verified synthetic
   recipient. Verify Twilio sender/trial/country policy and HTTPS callback signature URL.
   Inspect/contain all queued notifications. If only a global queue drain is available
   and other jobs could send, stop until one-message dispatch isolation is established.
6. Create one synthetic claim/link/send through supported staff APIs/UI with a retained
   idempotency key and consent record. Verify one provider message ID and signed status;
   do not call accepted proof of delivery. Disable sending again after that one action.
7. Open the secure link on desktop/mobile. Verify fragment removal, intentional exchange,
   invalid/expired/replayed link handling and no microphone prompt before Start Claim.
8. Start one browser voice connection. Confirm real microphone → LiveKit → AssemblyAI →
   runtime/Groq → claim tool → Sarvam → audible output, with correlated persistence.
   Space turns within the verified start budget. Stop at the first busy/rate error.
9. Test a short utterance, natural correction/interruption, pause, resume, single-tab
   ownership, browser disconnect and link recovery. Compare speakers/headphones
   deliberately; do not label echo or pronunciation fixed from offline tests.
10. Observe real typed field events and canonical form revisions. Make a direct customer
    correction while an older runtime proposal is pending; confirm the old write loses.
11. End and verify local capture is off, exact-room authority is retired, provider cleanup
    outcome is observable, and worker settlement completes before review/submission.
12. Review all required fields/evidence/confirmation blockers through their actual
    authorized roles. Confirm accuracy, then explicitly submit the synthetic intake.
    Refresh and retry the same operation safely; verify one durable submitted snapshot,
    customer read-only state and no automatic insurer action.
13. Restore the safe/off profile, verify no unexpected SMS/PSTN/media/STT-upload/handoff
    action, and preserve sanitized evidence. No production-readiness claim until the
    remaining live and operational checks actually pass.

Configuration note, not executed: CUSTOMER_VOICE_VERSIONS is a JSON object mapping the
authorized project UUID to its approved published version UUID. Configure it consistently
through existing process/deployment settings; do not edit the user's environment file
as part of this handoff. ASSEMBLYAI_SESSION_START_SCOPE must remain the same across
processes and regions sharing an account.

## L. Git handoff

Branch/HEAD unchanged: main at d4670d8559d851775c77f07815217d09274a6f81.
No staging, commit, push, history rewrite, merge or branch operation.
Remote synchronization was not fetched or asserted. The working tree is intentionally
dirty, containing the preserved checkpoint plus F.

Final preservation review: all 56 original pending paths remain present, .env matches
the original fingerprint, and the mission changes match the 38-file manifest above.
The final tree has 79 individual pending paths including the preserved earlier work;
nothing is staged. A credential-format scan of the mission files returned no matches.

Safe review commands from the repository:

    git status --short --untracked-files=all
    git diff --check
    git diff --stat

No commit/push command is required or authorized now. Any future publication must
review both the pre-existing work and this increment rather than blindly staging all.

## M. Final readiness classification

**Implementation complete with explicitly documented blockers.**

The offline customer/runtime/business contracts and safety regressions are verified.
Live provider readiness, delivered SMS, real microphone-to-speaker behavior, acoustic
quality, physical-device behavior and production acceptance remain unverified.
