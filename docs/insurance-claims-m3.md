# M3 — Claim-aware outbound voice calling

## Scope and evidence

The application still owns AgentRuntime, provider composition, worker leases and
PostgreSQL jobs. LiveKit supplies media and outbound SIP; Twilio Elastic SIP
Trunking is configured as a stored LiveKit outbound trunk, not a second dialer.
No Twilio REST dependency or replacement agent framework is introduced.

The automated acceptance path uses isolated PostgreSQL, fake LLM/STT/TTS, mocked
SIP and a fake media transport. It exercises audio input, transcription, the
published claim tool, canonical persistence and synthesized PCM output. This is
not evidence of microphone, LiveKit Cloud, carrier, PSTN or real-speaker success.

Implementation started on main at f71240d4fad38353f865d75a2236d7caf452b1d7 with
uncommitted Phase 1–2 and Stage 1 work. Those changes are preserved. Frontend,
provider provisioning, environment files and the development database are not
changed. No real call is authorized by running tests or starting workers.

## Persistent model

Migration `0032_claim_telephony`, parent `0031_claim_domain`, adds:

- `claim_call_requests`: project/claim/version, initiating staff actor, immutable
  destination snapshot, consent reference, reason, idempotency fingerprint,
  schedule/timezone, revisions, generation, cancellation and retry policy.
- `claim_call_attempts`: one telephone leg, distinct business attempt and runtime
  session, private room/participant identity, worker generation, provider IDs,
  reserved cost, dispatch intent, connection/end timestamps and safe error code.
- `claim_call_commands`: audited, idempotent create/cancel/reschedule commands.
- `claim_call_events`: deduplicated provider notifications and greeting admission.

Composite foreign keys keep request/claim/project/version/runtime/business-attempt
associations consistent. Unique runtime and business-attempt bindings, attempt
numbers, provider call IDs, room/participant IDs, request keys, and a partial
unique index for active requests per claim protect concurrent admission.
Existing version/session/claim-attempt tables gain supporting unique constraints.
No existing data is backfilled. `0031_claim_domain` is preserved.

The destination is sensitive application data in PostgreSQL, not encrypted by a
new application encryption layer. Restrict database/backups and deploy suitable
storage encryption. API views omit destinations and consent references; job
payloads contain request ID and generation only. Ordinary logs exclude numbers,
raw webhook bodies, claim values and provider exception messages.

## Lifecycle

`queued/scheduled → preparing → ready → initiating → connected → ending → completed`

Observed provider dialing may produce `dialing`. Ringing is not invented.
Other outcomes are `busy`, `no_answer`, `failed`, `cancelled`, `uncertain`.
Transitions are validated in `telephony/contracts.py`; terminal attempts cannot
be resurrected. Provider/API failures are normalized and sanitized.

A completed telephone leg does NOT mean completed claim intake. The business
attempt is left disconnected/incomplete after a conversation until a separate
supported intake-completion operation is performed. Required operator confirmation
and outstanding documents remain blockers. Nothing submits a claim to an insurer.

## Readiness and participant admission

Preparation creates an anonymous telephone runtime through SessionService, pinned
to the approved published version, then associates a business attempt. The
initiating operator is audited on the request, not invented as the customer.

The existing voice dispatcher discovers its dedicated room. After runtime/provider
composition, LiveKit connection and successful output-track publication, the
worker acknowledges readiness with its live assignment generation. Dial admission
rechecks ownership, runtime/room state, authorization and safety policy. A room,
ACTIVE status, process heartbeat or attempted track publication alone is not ready.

Telephone input requires the exact private participant identity, SIP participant
kind, matching server-provided attempt attribute, SIP call ID and active SIP
status. Every audio frame is gated, including reconnects and attribute changes.
Old-attempt and ordinary browser participants cannot provide claim answers.
Browser voice tokens cannot be requested for telephone rooms.
The development token endpoint also rejects the reserved telephone room prefix,
so it cannot bypass that boundary in a local development deployment.

A server-authored greeting uses the configured real TTS path and ordered output
after the expected participant is active. It creates no fake customer transcript.
Greeting admission is durable and not replayed automatically after a crash;
`greeting_started` is not a delivery receipt. Customer speech interrupts synthesis.

## Claims behavior

Stage 1 remains in force: bounded pinned-schema context, deterministic validation,
one atomic proposal batch per turn, server-owned base revisions, durable operation
receipts, explicit worker/turn fencing, and canonical form reload. Telephone
proposal authorization additionally checks current call eligibility, initiating
staff membership and the acknowledged worker generation. Cancellation blocks
further claim proposals.

Only customer-editable schema fields can be proposed. The v1 policy-number field
remains staff-only. Confirmation remains operator-review-only; an LLM statement
or phone answer is not identity verification or confirmation evidence. Already
committed proposals survive subsequent TTS, connection or transcript failures.

## Durable scheduling, dispatch and recovery

The existing background consumer explicitly claims `claim_call` jobs. The default
JobLedger consumer excludes these jobs, so unrelated consumers cannot dial.
Successful readiness polls release their leases and reset execution-failure
counters; telephone attempt counts are separate. Future instants are stored in UTC
with their IANA timezone. Requests require an explicit aware instant, avoiding
implicit interpretation of ambiguous local clock times.

Before an external dial invocation, the application commits an intent and then
performs a final fenced policy check. Provider calls run outside transactions.
The installed SDK's automatic failover is disabled for this adapter: one invocation
belongs to one durable intent. Application retries never assume exactly-once SIP.

After an intent, duplicate jobs and restarted workers only observe or terminate;
they do not dial again. Missing provider participants are not proof a timed-out
create never reached the server. Ambiguous dispatch stays uncertain and reserves
capacity. A provider-confirmed connection can resolve uncertainty; it is cleaned
up if cancellation or worker failure requires it.

Cancellation is persisted first and wakes cleanup. A late dial response is still
reconciled. Deleting a room while an unanswered create is uncertain does not prove
a participant cannot arrive later: the request remains uncertain and polling/
cleanup continues. There is deliberately no unsafe “force retry unknown call” API.
Unresolved cases require provider evidence and operational investigation.

Default automatic redial is off. Explicit retry only covers confirmed busy/no-answer,
at most two total telephone attempts, at least 900 seconds apart. Each retry gets
new business/runtime/room/participant identities. Auth/configuration/destination
failures and uncertain outcomes are not automatically redialed. Calling windows
and safety configuration are rechecked at dispatch.

The background loop restores missing/exhausted monitor jobs every 30 seconds.
Worker loss triggers safe call cleanup rather than an automatic replacement PSTN
call. An application/provider outage can delay cleanup; the SIP maximum call
duration is an independent backstop. Restoring monitoring does not redial an intent.
Fatal runtime/provider errors request durable cleanup as well; their sanitized
failure code remains on the request after termination.

## Webhooks

Configure LiveKit's webhook URL as `https://<approved-public-host>/v1/webhooks/livekit`.
The endpoint uses the official WebhookReceiver/TokenVerifier over the exact body,
including the signed SHA-256 binding. Invalid authentication returns 401, invalid
authenticated envelopes 422, oversized bodies 413, accepted/unknown events 204.

Events correlate by the private room and validated SIP participant attributes/IDs,
never an incoming claim ID. Event IDs are deduplicated. Notifications wake provider
reconciliation rather than blindly advancing lifecycle state. Delayed, out-of-order
and old terminal-attempt events cannot revive a call. Authenticated polling remains
the status source when webhook delivery is missing. No Twilio callback is assumed.

## Configuration — disabled by default

Run this safe local inventory from the repository root; it performs no network call:

```powershell
.venv\Scripts\python.exe -m xymphony_api.telephony.check
```

| Key | Purpose/default |
|---|---|
| `TELEPHONY_ENABLED` | Explicit outbound activation; false |
| `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | Existing LiveKit server configuration |
| `TELEPHONY_TRUNK_ID` | Stored outbound SIP trunk, kept out of logs |
| `TELEPHONY_CALLER_ID` | Carrier-authorized E.164 source number |
| `TELEPHONY_DESTINATIONS` | JSON map of exact approved E.164 numbers to operator-verified ISO countries |
| `TELEPHONY_ALLOWED_COUNTRIES` | JSON list of permitted ISO countries |
| `TELEPHONY_CONCURRENCY` | Global active/uncertain leg cap; 1 |
| `TELEPHONY_MAX_DURATION_SECONDS` | SIP and application duration bound; 300 |
| `TELEPHONY_RING_SECONDS` | SIP ring timeout; 30 |
| `TELEPHONY_READINESS_SECONDS` | Preparation deadline; 60 |
| `TELEPHONY_RETRY_DELAY_SECONDS` | At least 900 |
| `TELEPHONY_MAX_ATTEMPTS` | At most 2 |
| `TELEPHONY_CALL_RESERVE_MICROUNITS` | Conservative maximum cost reservation per leg; must be positive |
| `TELEPHONY_DAILY_BUDGET_MICROUNITS` | Global daily reservation budget; zero fails closed |
| `TELEPHONY_CALLING_START_HOUR_UTC`, `TELEPHONY_CALLING_END_HOUR_UTC` | Explicit UTC window; 9 to 17 |

E.164 syntax uses the existing Claims form-engine validator. No new numbering
dependency was installed. Exact destination approval and operator-verified country
mapping are mandatory: this is not automatic geographic or carrier validation.
No arbitrary phone number supplied by an LLM or call-request body is accepted.

Cost reservations are admission limits, not a verified tariff or guarantee of the
final invoice. Set reserves conservatively for carrier, LiveKit and AI services,
and configure independent provider spending limits. Retained attempts consume the
reservation for their UTC day, including failures. Verify recipient-local calling
hours separately; the UTC window does not establish jurisdictional compliance.

Calling authorization requires owner/admin/developer membership, an auditable
consent reference and reason. Scheduled work rechecks membership. The consent
reference is a staff attestation to an external consent record, not automated
legal verification. Recording, SMS/WhatsApp, customer links, PDF, documents,
analytics, insurer submission and frontend integration remain deferred.

## Validation commands

From the repository root:

```powershell
.venv\Scripts\python.exe -m pytest tests/unit/api tests/unit/runtime tests/unit/tools tests/unit/runtime_worker tests/unit/realtime tests/integration/claims tests/integration/m3_regression -q --tb=short
.venv\Scripts\python.exe -m mypy
.venv\Scripts\python.exe -m ruff check .
git diff --check
```

Integration fixtures create uniquely named local test databases on verified Docker
PostgreSQL port 5433 and retain them. Existing job/lease/migration regressions run
against a separate new database. Original regression assertions remain active;
the job helper accepts the explicitly attested unique local test name as well as
its historic test target. Earlier retained databases are never dropped. Migration
regression tests may create and remove their own fresh temporary databases.

## First controlled real-phone acceptance — manual, billable, opt-in

Do not execute the call-creation step until the account owner authorizes exactly
one destination and budget. No real call was placed during implementation.

1. Configure an eligible LiveKit project and Twilio Elastic SIP trunk, its termination
   authentication, permitted caller ID and destination permissions. Register the trunk
   in LiveKit. Verify the account's actual entitlements and funding. Keep trunk
   credentials in the provider secret configuration, not repository files.
2. Configure the listed application safety settings and existing LLM/STT/TTS keys.
   Use an account-verified LLM model with tool calling; do not assume a Groq model
   is available just because its name is supported by code. Verify calling consent,
   recipient timezone/hours and independent provider cost limits. Recording stays off.
3. Deploy the approved HTTPS webhook endpoint and configure it in LiveKit.
4. Start Docker Desktop and run the existing `docker compose up -d postgres` from
   the repository root. Back up the intended database and verify host/port/name. Only
   an authorized operator should later run the migration below. It was NOT run on
   the development database during implementation:

   ```powershell
   Set-Location 'C:\Users\mdsai\OneDrive\Desktop\Xymphony voice\Xymphony-Voice\apps\api'
   uv run --env-file ../../.env alembic upgrade head
   uv run --env-file ../../.env alembic current
   ```

5. In three separate PowerShell terminals at the repository root, start:

   ```powershell
   uv run --env-file .env uvicorn xymphony_api.main:create_app --factory --host 127.0.0.1 --port 8000
   # Separate terminal:
   uv run --env-file .env xymphony-runtime-worker --serve
   # Separate terminal:
   uv run --env-file .env xymphony-background-worker
   ```

6. Verify `GET http://127.0.0.1:8000/v1/health` and `/v1/ready`, the configuration
   inventory and worker health commands in the existing operations documentation.
   The dashboard is not needed for backend acceptance.
7. Authenticate through the existing API, retaining the token privately. Select a
   project and a published agent version whose tools include
   `{"tool_name":"propose_claim_fields","enabled":true}`. Use the existing
   version create/update/publish APIs; do not modify a published version in place.
8. Register a new fictional claim through `POST /v1/projects/{project}/claims`, with
   the approved phone in `contact_phone`, `assistance_mode:"immediate"` and a unique
   `Idempotency-Key`. Retain the canonical claim ID and revision.
9. **This step dials a real phone once eligible.** POST to
   `/v1/projects/{project}/claims/{claim}/calls`, authenticated, with a unique
   `Idempotency-Key` and:

   ```json
   {
     "agent_version_id": "<published-version-uuid>",
     "expected_claim_revision": 1,
     "consent_reference": "<approved-consent-reference>",
     "reason": "Authorized controlled M3 acceptance",
     "retry_enabled": false
   }
   ```

10. Poll GET on that call request. Confirm readiness precedes intent/dialing, then
    answer the phone. Verify a clear greeting, transcription and spoken replies.
    Supply a fictional location and exact decimal damage estimate together; correct
    one answer on a later turn. Retrieve the claim/form and runtime messages by the
    returned runtime-session ID. Confirm persisted values, revisions, tool metadata,
    and absent confirmation proofs. Do not use real policy or sensitive accident data.
11. Test a concurrent operator correction: the earlier runtime proposal must conflict
    instead of overwriting it. Repeat a proposal receipt without creating another write.
12. Hang up and verify room/leg cleanup and persistent incomplete claim state. For a
    separate explicitly authorized retry test, use a new call request and verify fresh
    attempt/runtime identities while the stable claim/form remains the same.
13. To cancel, POST `/{call_request_id}/cancel` with an idempotency key and
    `{"expected_revision":<latest>,"reason":"Stop acceptance"}`. Confirm cleanup,
    not just UI state. Rescheduling is available only before an attempt is prepared.
14. Inspect any uncertain outcome through provider evidence; never create a replacement
    call merely to make a stuck request appear successful. Record the real answer,
    audio, persistence and cleanup evidence before marking carrier acceptance passed.

Official setup references:
[LiveKit outbound calls](https://docs.livekit.io/telephony/making-calls/outbound-calls/),
[Twilio trunk configuration](https://docs.livekit.io/telephony/start/providers/twilio/),
[SIP participant attributes](https://docs.livekit.io/reference/telephony/sip-participant/),
[authenticated webhooks](https://docs.livekit.io/intro/basics/rooms-participants-tracks/webhooks-events/).

## File manifest for the remaining M3 implementation

Created:

- `apps/api/alembic/versions/0032_claim_telephony.py`
- `apps/api/src/xymphony_api/telephony/`: `__init__.py`, `check.py`, `config.py`,
  `contracts.py`, `events.py`, `jobs.py`, `models.py`, `orchestration.py`,
  `readiness.py`, `repository.py`, `service.py`
- `apps/api/src/xymphony_api/routes/claim_calls.py`
- `apps/api/src/xymphony_api/routes/telephony_webhooks.py`
- `packages/realtime/src/xymphony_realtime/livekit_sip.py`
- `packages/realtime/src/xymphony_realtime/telephony.py`
- `tests/integration/claims/test_telephony.py`
- `tests/integration/m3_regression/conftest.py`
- `tests/integration/m3_regression/test_existing_m3_regressions.py`
- `tests/unit/realtime/test_livekit_sip_adapter.py`
- `docs/insurance-claims-m3.md`

Modified relative to the Stage 1 checkpoint:

- `apps/api/alembic/env.py`
- `apps/api/src/xymphony_api/claims/models.py`, `claims/runtime_adapter.py`
- `apps/api/src/xymphony_api/jobs.py`, `main.py`, `models.py`, `services.py`
- `apps/api/src/xymphony_api/routes/health.py`, `routes/jobs.py`, `routes/dev_livekit.py`
- `apps/runtime-worker/src/xymphony_runtime_worker/background.py`, `main.py`
- `packages/agent-runtime/src/xymphony_runtime/bridge.py`, `runtime.py`
- `packages/realtime/src/xymphony_realtime/livekit_transport.py`
- `scripts/packaging-smoke.py`
- `tests/integration/job_helpers.py`, `test_backup_restore.py`, `test_m4_migrations.py`
- `tests/integration/claims/test_claims.py`

Other dirty files belong to the preserved Phase 1–2/Stage 1 checkpoint. No frontend
files, package dependencies, lockfiles or environment files were changed.

## Recorded validation — 16 October 2026

| Check | Actual result |
|---|---|
| Combined unit/API/claims/runtime/tools/worker/realtime/job/lease/migration regressions | 861 passed, 0 failed, 0 skipped; 21 deprecation warnings |
| Focused telephony database acceptance file | 38 passed; 3 deprecation warnings |
| Stage 1 standalone runtime integration file | 23 passed |
| Full project mypy | Passed, 199 source files |
| Ruff on all changed/new Python files | Passed, 59 files |
| Repository-wide Ruff | 48 existing findings in 8 untouched files; verified identical at HEAD |
| Migration graph | Single head 0032_claim_telephony, parent 0031_claim_domain |
| git diff --check and new-source whitespace | Passed |
| Real SIP/carrier/telephone acceptance | UNVERIFIED; no real call placed |

The broad command recorded above was rerun after fixing intermediate test fixture
errors, duplicate synthetic provider IDs and old migration-head expectations.
No existing test was deleted, skipped or weakened. The added regression harness
keeps its API and database fixtures on the same new isolated database.

Read-only configuration inventory found existing LiveKit/AssemblyAI/ElevenLabs/
Groq settings present, but outbound calling disabled and trunk ID, caller ID,
approved destinations/countries and monetary reservations absent. Presence does
not establish that credentials, model access or provider accounts work.

A read-only query confirmed the development database at 127.0.0.1:5433 remains
`0030_response_feedback`. It was not migrated or reset. Deploying this checkpoint
requires a later deliberate migration before readiness can pass. Branch remains
main at f71240d4fad38353f865d75a2236d7caf452b1d7, with preserved prior work and new
M3 changes uncommitted. No commit, push, branch operation or paid provisioning ran.

Status: IMPLEMENTATION COMPLETE; REAL TELEPHONY ACCEPTANCE PENDING.
