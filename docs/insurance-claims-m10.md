# M10 — Human takeover and escalation

The original roadmap remains M1–M11. This implements M10 on the existing claims,
AgentRuntime, SIP orchestration, supervisor UI, claim SSE and JobLedger. M11 is
still future production hardening. Local adapter acceptance is not real SIP or
microphone acceptance. Real provider operations remain disabled by default.

## Identity, authorization and persistence

Migration `0037_claim_handoffs` follows `0036_claim_call_media`. It adds
`claim_handoffs` and `claim_handoff_audit`; it does not backfill or change claims.
A composite FK binds attempt/project/claim. The authoritative call attempt already
has composite links to its call request, agent version, business claim session and
runtime session. Responses resolve those identifiers through that relationship.
There is one durable escalation lifecycle per attempt, including after rejection;
repeated triggers return that lifecycle instead of reopening it. A later call
attempt has its own escalation. Terminal requests cannot be acquired again.

Only current organization owners/admins can view private supervisor queues,
context or issue handoff commands. Customer cookies grant no staff API access.
Organization locking serializes authorization, acceptance and idempotency. The
handoff revision rejects stale operations. One supervisor atomically accepts for
themselves; no arbitrary-user assignment or automatic availability matching is
performed. Other supervisors cannot steal an authorized owner's call. If that
owner loses authority, another authorized supervisor can reconcile/release/end
the interaction, with their actor recorded in the audit.

Command receipts bind project/key to actor, attempt and exact request body. An
ambiguous browser retry preserves its original body/key in session storage.
Action-specific keys prevent a pending start from replaying as release. Audit
rows record bounded reason codes, actors, timestamps and metadata projections;
they contain no transcript, destination, SIP payload, token or generated summary.

## Escalation and policies

* Operator: connected attempt → Request human assistance in call history.
* Telephone customer/agent: attach published `request_human_assistance` alongside
  `propose_claim_fields` using existing tools configuration. Its server-bound
  handler requires a live admitted turn and fenced telephone claim binding. Tool
  arguments contain only a bounded reason (`customer_request`, `agent_request`,
  `runtime_failure`), never claim/session identifiers. Pending explicitly means
  waiting for a supervisor, not a promise of immediate connection.
* Tool failure policy: optional `HANDOFF_TOOL_FAILURE_THRESHOLD` (2–20). Existing
  recovery examines actual persisted `tool.execute` failures for the same runtime
  and worker generation. It creates one request when the configured bound is met.
* Duration policy: optional `HANDOFF_ESCALATION_DURATION_SECONDS` (30–1800), checked
  by the existing call monitor. It requests assistance and preserves the existing
  call-duration ceiling. No threshold is enabled by default.
* Fatal runtime error: with `HANDOFF_ENABLED=true`, a connected telephone call
  requests human help before its worker shuts down. With handoff disabled the
  existing M3 cleanup policy remains intact. This is an explicit deployment policy.

No model guesses or lexical keyword matching substitute for a durable trigger.
No supervisor availability is inferred from a dashboard being open. Unaccepted
requests expire after `HANDOFF_WAIT_SECONDS` (default 300, 30–1800).

## State and actual control

Normal path:

`pending → accepted → preparing → inviting → waiting → active → releasing → released`

`accepted` is durable exclusive self-assignment. Pending/accepted may be rejected,
cancelled or expired. The call ending transitions an unfinished handoff to `ended`.
Preparation may fail; ambiguous provider/yield/join/disconnect results become
`uncertain`, requiring deliberate reconciliation. Invalid transitions are rejected.
`failed` and `unavailable` are represented separately from a joined human. History
keeps every transition and command receipt.

Start first persists the AI fence and an operator identity. Autonomous claim
proposals, conversation persistence, workflow writes, tool dispatch and voice
output use existing execution/ownership boundaries with the new handoff check.
Claim writes share the organization lock with handoff admission. Late model
proposals cannot rebase onto newer claim state. Already dispatched external side
effects cannot be undone: their existing invocation receipts remain available as
running/uncertain, and the handoff context exposes bounded receipt metadata.

The existing voice worker polls its assignment every five seconds. On a handoff
fence it shuts down that session's bridge, stops/cancels its own runtime tasks and
disconnects its media transport. It does not kill the process, delete the customer
room or cancel other sessions. Only after teardown/disconnection does the current
worker generation acknowledge yield. Session-status shutdown writes keep their
lease guard, while autonomous writes use both lease and handoff fences. Reconnects
cannot bypass the persistent handoff fence.

Only after yield acknowledgement does the handoff job commit an invite intent and
invoke the provider. A later execution observes that identity; it never repeats
the invite. Active requires BOTH a confirmed matching operator SIP participant
and persisted AI-yield evidence. Provider acceptance and human join have separate
timestamps. A signed webhook is only a deduplicated wakeup hint; authoritative
provider polling determines presence. Untrusted browser clients cannot assert
join/yield success.

`HANDOFF_JOIN_SECONDS` (default 90, 30–180) bounds yield/join waiting. Unknown or
unconfirmed outcomes stay uncertain, not active. Automatic monitoring stops at an
absolute one-hour handoff bound or an uncertain state; each existing recovery
cycle scans at most 100 rows. Each ledger job retains the existing bounded lease
and three-attempt policy. Exhaustion is visible. Reconciliation observes before
any further action and never redials an ambiguous invitation.

## Supported LiveKit mechanism and deployment prerequisites

The installed SDK exposes `transfer_sip_participant`, `create_sip_participant`,
`get_participant`, `update_participant` and `remove_participant`. M10 uses an
**additional authorized SIP operator leg in the existing customer room**, rather
than a blind PSTN redirect. `LiveKitHandoff` issues the real installed
`CreateSIPParticipantRequest`, hides phone numbers, sets a server identity and
`xymphony.handoff` attribute, then verifies SIP kind, identity, attribute, call ID
and active status with `get_participant`. Release removes only that identity.
Tests use SDK protobuf objects and async test clients; they do not contact LiveKit.

Real operations require explicit later operational approval, configured LiveKit
credentials, enabled existing SIP telephony/trunk/caller settings, and:

* `HANDOFF_ENABLED` (default false).
* `HANDOFF_OPERATORS`: JSON mapping authorized staff UUIDs to approved E.164
  destinations. Values are secret settings and never public API properties.

No arbitrary browser-supplied destination, trunk or participant identity is
accepted. The UI disables start when the production configuration or owner is
ineligible. These settings were NOT enabled or changed in the development `.env`
during M10. No real SIP/PSTN call, invitation, redirect, SMS or WhatsApp was made.

Return to AI is explicitly unsupported: release never restarts the old runtime or
removes its fence. There is no copilot mode. The operator may release for follow-up
or end the call through the existing authorized CallService/JobLedger cleanup.
An end command reports `call_end_requested` until call reconciliation verifies
termination; it does not fabricate completion. An ended in-flight invite is
reconciled by a bounded, idempotent operator-removal cleanup job. Ambiguous release
before an invite is resolved remains uncertain even if an initial poll is empty;
release intent persists so a late operator is removed rather than made active.

Real room continuity, SIP ringing/answer/failure, actual worker media disconnection,
human audio, customer disconnect timing and carrier behavior require a separately
authorized live environment. The application cannot guarantee carrier continuity.

## APIs, context, events and UI

Project base: `/v1/projects/{project_id}`.

| Method/path | Purpose |
|---|---|
| GET `/supervision/handoffs?state=&limit=25&offset=0` | Bounded owner/admin queue |
| GET `/supervision/handoffs/{id}` | Typed correlated status |
| GET `/supervision/handoffs/{id}/context` | Typed persisted facts, media state, outstanding receipts and history |
| POST `/claims/{claim}/call-history/{attempt}/handoff` | Revision/idempotency protected command |

POST uses `Idempotency-Key` and `{action, expected_revision, reason}`. Actions:
request, accept, reject, cancel, start, reconcile, release, end_call. Provider
confirmation is deliberately not a client-writable action. Unsupported return-to-AI
actions fail validation. Existing generic job cancel/retry endpoints cannot bypass
handoff authorization and state controls.

Context uses the authoritative pinned claim form/status/progress; it labels
provenance, includes bounded consent/artifact/receipt metadata and supplies no fake
conversation summary. It exposes no hidden reasoning, system prompt, provider
credentials, raw tool results or unrelated claim. Private transcript/recording
access stays with M8's authorized retention-aware endpoints.

Transitions append metadata-only `ClaimChanged` events in the SAME transaction,
with category `handoff`, using existing scoped stream ordering and SSE retention.
The supervisor queue polls persisted state every five seconds; selected claims
also subscribe to existing SSE. Duplicate events trigger refresh rather than
append duplicate rows. Fetches use abort/sequence guards and clear private context
on authorization failures. The UI shows separate acceptance, join and yield
evidence and labels uncertain results. Context facts are rendered as text, not HTML.

Failure settlement of an already-admitted turn has a separate, narrow lease guard.
It may mark that turn uncertain/cancelled after the autonomy fence starts, but it
cannot admit a new turn, publish an answer, execute a tool or update claim facts.
The receipt must belong to the same project and runtime. An automated test runs
the actual AgentRuntime and RuntimeMediaBridge teardown with a fake media
transport, then acknowledges yield under the real database worker lease.

Call-history expansion exposes Request human assistance. Supervisor monitoring
contains the queue, filter, acceptance/rejection/cancel, eligible start,
reconciliation, release, end-call and context/history controls. Capability and
server authorization remain authoritative; hiding a control grants no permission.

## Safe local validation

From repository root, with the existing venv and Docker pgvector on localhost:5433:

```powershell
.venv/Scripts/python.exe -B -m pytest -p no:cacheprovider tests/unit/api/test_handoff_provider.py tests/integration/claims/test_handoff.py tests/integration/claims/test_handoff_migration.py -q --tb=short
.venv/Scripts/python.exe -B -m pytest -p no:cacheprovider tests/unit/api tests/unit/runtime tests/unit/tools tests/unit/runtime_worker tests/unit/realtime tests/integration/claims tests/integration/m3_regression -q --tb=short
.venv/Scripts/mypy.exe
.venv/Scripts/ruff.exe check apps/api/src apps/runtime-worker/src packages tests/integration/claims tests/manual
git diff --check
```

These claim fixtures create unique retained `xymphony_test_*` databases. Never run
the generic parent integration fixtures against a shared/dev database. Fresh
schema creation and an isolated 0036→0037 additive upgrade preserve prior rows.
No migration was applied to the configured development database.

Dashboard commands from `apps/dashboard`:

```powershell
node --experimental-strip-types --test app/lib/claim-operation.test.mjs app/lib/claims-state.test.mjs app/lib/claims-proxy.test.mjs app/lib/call-history.test.mjs app/lib/handoff-state.test.mjs
npx tsc --noEmit
npm run lint
npm run build -- --webpack
```

OneDrive's preexisting `.next` reparse-point unlink problem can block in-place
builds. Validation used a source-only snapshot outside OneDrive with the existing
node_modules junction; no environment files or secrets were copied. Do not delete
the user's OneDrive tree or junction to work around this.

### Deterministic browser acceptance

```powershell
# Terminal 1, repository root. Creates a fresh isolated DB, never real providers.
.venv/Scripts/python.exe -B -m tests.manual.claims_browser_server --handoff
# Terminal 2, apps/dashboard
$env:NEXT_PUBLIC_API_BASE_URL='http://localhost:8002'
$env:CUSTOMER_API_BASE_URL='http://localhost:8002'
npm run dev -- --webpack --port 3002
```

The explicit `tests/manual/handoff_fixture.py` dependency override supplies a
synthetic worker-yield acknowledgement and synthetic SIP operator observations.
It is not imported by production startup and has no environment-selectable adapter.
Its disposable account is defined only in the harness; no real account credentials
belong in this document. Sign in, open the fixture claim, expand its connected
attempt, request human assistance, open supervisor queue, accept/start, inspect
separate confirmations/context, release and refresh. End-call uses the real
application command; carrier termination is covered by the deterministic M3 SIP
adapter in integration tests. No real microphone/audio is used in this harness.

## Remaining live acceptance / M11

M10 application-side coverage does not establish a working real human phone call.
Before real deployment, separately authorize and demonstrate provider/trunk access,
operator destination approval, customer/operator media, worker teardown under load,
network partition and late-leg cleanup, verified webhook delivery, carrier limits
and operational cost/availability monitoring. Browser operator microphone joining
and return-to-AI are not implemented capabilities. M11 remains separate; this
milestone does not assert production readiness or legal compliance.

## M10 file inventory

New files:

* `apps/api/alembic/versions/0037_claim_handoffs.py`
* `apps/api/src/xymphony_api/telephony/handoff_models.py`
* `apps/api/src/xymphony_api/telephony/handoff.py`
* `apps/api/src/xymphony_api/telephony/handoff_jobs.py`
* `apps/api/src/xymphony_api/telephony/handoff_provider.py`
* `apps/api/src/xymphony_api/routes/handoffs.py`
* `apps/dashboard/app/claim-supervision/handoff-queue.tsx`
* `apps/dashboard/app/lib/handoff-state.ts`
* `apps/dashboard/app/lib/handoff-state.test.mjs`
* `tests/integration/claims/test_handoff.py`
* `tests/integration/claims/test_handoff_migration.py`
* `tests/unit/api/test_handoff_provider.py`
* `tests/manual/handoff_fixture.py`
* `docs/insurance-claims-m10.md`

Extended existing files (including files already untracked before M10):

* `README.md`: documentation index.
* `apps/api/alembic/env.py`: M10 model metadata import.
* `apps/api/src/xymphony_api/main.py`: handoff router registration.
* `apps/api/src/xymphony_api/jobs.py`: dedicated kind protection and terminal effect.
* `apps/api/src/xymphony_api/routes/jobs.py`: prevent direct cancellation bypass.
* `apps/api/src/xymphony_api/routes/health.py`: readiness expects source head 0037.
* `apps/api/src/xymphony_api/turn_receipts.py`: lease-only failure settlement after yield fencing.
* `apps/api/src/xymphony_api/claims/runtime_adapter.py`: scoped escalation tool and claim fence.
* `apps/api/src/xymphony_api/telephony/orchestration.py`: deliberate worker yield, opt-in duration trigger, verified call-end handoff cleanup.
* `apps/api/src/xymphony_api/telephony/readiness.py`: opt-in runtime failure escalation.
* `apps/api/src/xymphony_api/telephony/events.py`: signed operator-event correlation and reconciliation hints.
* `apps/runtime-worker/src/xymphony_runtime_worker/background.py`: existing consumer/recovery integration.
* `apps/runtime-worker/src/xymphony_runtime_worker/bootstrap.py`: separate autonomy and cleanup fences.
* `apps/runtime-worker/src/xymphony_runtime_worker/main.py`: stop session bridge and acknowledge yield.
* `apps/dashboard/app/claim-management/[claimId]/call-history.tsx`: request assistance control.
* `apps/dashboard/app/claim-supervision/page.tsx`: integrated queue.
* `tests/manual/call_media_fixture.py`: opt-in connected-call fixture reuse.
* `tests/manual/claims_browser_server.py`: explicit handoff harness flag.
* `scripts/packaging-smoke.py`: expected source migration head.
* `tests/integration/test_backup_restore.py`: expected source migration head.
* `tests/integration/test_m4_migrations.py`: expected source migration head.
* `tests/integration/claims/test_claims.py`: expected source migration head.
* `tests/integration/claims/test_review_migration.py`: expected source migration head.
* `tests/integration/claims/test_call_media_migration.py`: expected source migration head.
* `tests/integration/claims/test_access_backup.py`: expected source migration head.

No `.env`, dependency, lockfile or Docker configuration changes were introduced by
M10. Their preexisting uncommitted state was preserved. No Git fetch/branch change,
commit, push, reset, clean, stash, merge or development DB migration was performed.

## Recorded acceptance results (2026-10-17)

* Combined safe regression command above: **1,007 passed**, 32 dependency/API
  deprecation warnings, no failures or skips.
* Focused M10 command: **29 passed**, including installed SDK shapes, isolated
  0036→0037 migration, concurrent acceptance, stale lease, callback deduplication,
  ambiguous/late invitation release, revoked-owner cleanup, duration/tool policies,
  late claim proposal rejection and actual bridge teardown with fake media.
* Frontend Node command: **22 passed**.
* TypeScript: passed. ESLint: zero errors; one existing warning in
  `agents/[id]/voice/page.tsx:110`, no M10 warning.
* Ruff: passed. Mypy: **230 source files**, no issues. `git diff --check`: passed.
* Webpack production build: passed in the external source snapshot. **58** app/public
  source files compared against repository originals with no hash mismatches.
* API wheel: built successfully; M10 Python modules present. Alembic source remains
  in the existing repository/deployment migration layout, not inside the API wheel.
* Browser/API/DB application workflow: sign in → connected fixture call → request
  → queue/context → accept → prepare/yield → accepted → joined/active → release,
  refresh/persistence and state filtering. Separate final browser fixture:
  end-call command → existing call orchestrator → cancelled call / ended handoff →
  operator cleanup audit. Browser error/warning log query returned an empty list.
  **All operator/SIP/worker acknowledgements here are explicit test adapters.**
* Read-only development DB check: localhost:5433, vector 0.8.6,
  `0030_response_feedback`; no `claim_handoffs` table. Source head is the single
  `0037_claim_handoffs`. Normal development needs a separately authorized upgrade
  before using M1–M10 APIs; it was deliberately not performed here.
* Git: main, HEAD `f71240d4fad38353f865d75a2236d7caf452b1d7`.
  Before M10: 28 tracked modifications / 107 untracked files. After M10:
  29 tracked modifications / 121 untracked files. Existing work retained.

Overall **PARTIAL**: application-side implementation and deterministic acceptance
are demonstrated; an actual operator SIP join and real human media continuity
remain unverified and were explicitly prohibited during this task.
