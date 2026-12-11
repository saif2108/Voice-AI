# M4 implementation and acceptance report

Date: 2026-10-07. Evidence refers to this local audit, not a production deployment.

## A. Executive assessment

**M4 NOT COMPLETE: the final live voice acceptance gate remains blocked.**
The M4 reliability implementation and local automated gate are implemented and
validated. Actual Groq text, document-grounded RAG, calculator execution, durable
indexing/evaluation and conversation inspection passed. Current physical voice
acceptance is not proven. ElevenLabs returned `quota_exceeded` with zero remaining
credits, preventing the final repeated real-provider audio test. An earlier
intervening voice turn became uncertain without a proven root cause; that remains
an investigation item rather than an inferred fix.

No availability percentage or production capacity guarantee is claimed.

## B. Git and scope

- Starting baseline: clean `main`, `fd5a78345f2a6f1b207356f19a548b940f42b5c5`.
- Implementation checkpoints pushed to `origin/main`:
  - `afbdcf7`: configuration and fenced worker foundation.
  - `9a7325c`: durable turn receipts and publication boundaries.
  - `17cd930`: durable jobs, resource admission and operational safeguards.
- Final checkpoint contains this report, the progress update and five dashboard
  version-list consumers, including the corrected Overview version summary.
  Its hash and verified push/status are reported in the final user-facing report.
- Actual `.env` and native Windows PostgreSQL on port 5432 were not changed.
  The existing Docker PostgreSQL/pgvector development instance uses port 5433.
- No mock replaces the user-facing provider, knowledge or tool paths.

## C. Phase status

| Phase | Implementation | Evidence and remaining gate |
|---|---|---|
| M4.1 configuration/database/lifecycle | Implemented | Typed production validation, pool deadlines, readiness and lifecycle tests |
| M4.2 ownership/fencing/drain | Implemented | SQL ownership guards, generation takeover, capacity, heartbeat/failure/drain tests |
| M4.3 receipts/immutable boundaries | Implemented | Duplicate/concurrent/crash tests; atomic exchange; publication serialization |
| M4.4 durable jobs | Implemented | SQL claim/retry/cancel/generation tests; actual indexing and evaluation completed |
| M4.5 provider/resource protection | Implemented | Shared admission, cooldown and bounds tests; real Groq execution |
| M4.6 RAG/database/retention | Implemented | Actual retrieved facts reached LLM; generation tests; measured query plans; bounded retention |
| M4.7 observability/packaging/recovery | Implemented | Image builds, non-root startup/shutdown, fresh migrations and isolated restore tests |
| M4.8 final reliability gate | PARTIAL | Automated regression/load/failure checks passed; latest live voice and deployment-specific gates remain |

Implementation spans `apps/api`, `apps/runtime-worker`, runtime/provider/RAG/storage
packages, dashboard consumers, migration files, scripts, Docker/Compose and docs.
The detailed checkpoint diffs identify exact changed files. Operational references:
`production-architecture.md`, `production-operations.md`, `production-deployment.md`,
`worker-reliability.md`, `failure-recovery.md`, `backup-restore.md`,
`evaluation.md`, `observability.md` and ADR 007.

## D. Migrations

Development is at `0021_operation_worker_context`; fresh database migration and
baseline upgrade checks passed. No downgrade or manual schema replacement was used.

| Revision | Purpose |
|---|---|
| 0014_worker_fencing | Process registration, renewable leases and assignment generations |
| 0015_turn_receipts | Durable request identity and active-turn uniqueness; preserve generation on worker retirement |
| 0016_background_jobs | SQL jobs/checkpoints and document indexing generations, including existing-data backfill |
| 0017_generation_chunk_positions | Generation-specific chunk uniqueness and retrieval/indexing constraints |
| 0018_provider_admission | Shared finite provider admission leases and cooldown state |
| 0019_required_knowledge | Explicit fail-closed knowledge configuration |
| 0020_auth_admission | Shared hashed-IP authentication admission |
| 0021_operation_worker_context | Actual worker/process/assignment epoch on recorded operations |

The partial unique active-turn index enforces one accepted/running turn per session.
Worker ownership and generation checks occur inside protected-write transactions.
Chunk uniqueness is scoped to its indexing generation. Query plans were measured;
the tested HNSW experiment was removed because PostgreSQL did not use it for the
tested query shape and observed tail timing was worse. No HNSW speedup is claimed.

## E. Worker reliability

PostgreSQL remains authoritative. Voice and background processes register with
15-second leases and heartbeat every five seconds. Session assignments carry
generations. Protected persistence, workflow checkpoints, provider and media
boundaries validate ownership; stale workers cannot publish protected state.
Normal shutdown drains for a bounded 15 seconds while renewing ownership.
Heartbeat failure fences before cancellation, without reviving a lost lease.
The supervisor hard stop is 30 seconds. CPU work retains capacity until it actually
returns; cancellation does not pretend native work has stopped.

Default local capacity is two voice assignments and one background worker slot.
These are limits, not demonstrated real-provider concurrency guarantees.
Polling is bounded with failure backoff; completed-room state does not grow forever.
Failure marking serializes with session claims so an old worker cannot overwrite a
new owner. Tests exercise competing claims, stale takeover and lost-owner writes.

Both development workers were refreshed from current source after confirming zero
active work. Both worker health probes and API readiness passed afterward.

## F. Turn reliability

Text `Idempotency-Key` maps to a durable receipt; completed repeats return stored
answers, changed input and unresolved execution return 409. Voice speech turns use
the same receipt boundary. One active turn per session is enforced in SQL.
User/assistant exchange and completed receipt commit atomically. Interrupted running
receipts are uncertain and never automatically replayed; admission retires expired
active receipts to uncertain. External provider/tool effects cannot be guaranteed
exactly once after a crash. A discovered HTTP success-after-persistence-failure bug
was fixed by checking the retained terminal turn rather than a cleared turn pointer.

## G. Durable jobs

PostgreSQL `SKIP LOCKED` claims use 30-second leases and generation fencing.
Automatic retries are bounded to three attempts with backoff. Cancellation is
terminal; manual retry also checks quota. Upload/reindex enqueue durable work;
CPU encoding occurs outside the database transaction. Publishing chunks, active
generation and completed job is atomic. Failed reindex preserves last good knowledge;
published versions pin generations. Evaluation snapshots cases/version and checkpoints
session identity before provider calls. Completed cases are skipped on recovery;
uncertain execution is surfaced instead of automatically replayed.

Actual UI ingestion reached Indexed/one chunk. Actual UI evaluation completed one
passing case, zero failures/errors; SQL recorded an actual successful retrieval.

## H. Providers and resource bounds

Account admission keys use credential fingerprints, not raw credentials. Defaults:
Groq/OpenAI four, STT/TTS two, 60-second deadline, finite lease and 30-second rate-limit
cooldown. Explicit release runs on completion/close; finite expiry remains the
safety boundary if close fails. SDK LLM automatic retries are disabled. Published
LLM/STT models take precedence over legacy environment model overrides.
Production publishing rejects disabled providers before external execution.

Bounds include 12 MiB HTTP bodies, 10 MiB uploads, 1,000 project documents/50 MB,
20 queued jobs, two evaluations, 1,200-second evaluation deadline, 200 workflow
nodes/400 edges/256 KiB/depth 16, 64 KiB provider parameters, 16 tool calls and
32 KiB tool results. Event/turn/STT/bridge queues are bounded. History is capped
at 200 messages with explicit token budgets. Capacity failures are explicit rather
than fake success.

Live audio investigation fixed: admission wrappers hiding output-audio resolution;
burst scheduling without backpressure; oversized/odd PCM boundaries; duplicate final
audio; and swallowed transport publish failures. PCM is split to bounded frames,
odd sample carry is retained, incomplete samples fail, and stream caches are bounded
and consumed. Transport errors now fail the turn and surface to the UI.
ElevenLabs quota errors are actionable and non-retryable. These fixes have regression
evidence; they do not prove the unresolved live uncertain turn was fixed.

## I. RAG

Embedding initialization is cached, pinned and single-flight. Encoding has one native
capacity slot with batch size 16; retrieval has two, retained until native work ends
even if the awaiting caller times out. Retrieval timeout is 15 seconds; warmup HTTP
60 seconds/worker 45 seconds. Provider awaits do not retain bootstrap/history SQL
transactions. Required knowledge fails before an ungrounded LLM response on empty,
failed, missing or timed-out retrieval; optional knowledge reports degradation.
Project and generation scope are validated in SQL.

Actual Groq answers used document facts **ORCHID-FJORD-M4-739** and **03:17 UTC**.
Recorded operations confirmed retrieved chunks, not merely an answer matching an
expected string. Model policy remains pinned English BGE-small, 384 dimensions;
Hindi retrieval quality is not established by this audit.

The local deterministic load harness measured 12 HTTP calls at concurrency four,
all 200, approximately 316 ms median/743 ms p95; 20 assignment attempts accepted
four/rejected sixteen under the configured test limit. Twenty indexing jobs completed;
overflow was 429. Two evaluation starts were accepted and the third rejected by
capacity. Actual 5,000-vector queries measured about 44 ms median/50 ms p95 in the
tested environment. These measurements use deterministic providers and do not
establish production or external-provider throughput.

## J. Security

Production configuration requires explicit database configuration, strong JWT signing
secret, HTTPS CORS origins and credentials for enabled providers. Development routes
are disabled outside development. Recursive provider-parameter validation rejects
credentials; validation/logging omit secret input and SQL parameters. Authentication
admission uses hashed IP state (20/minute). Existing tenant/RBAC/tool authorization
remains enforced; ownership removal/demotion serializes against the last-owner rule.
Published tool definitions cannot be changed/deleted. Upload limits reject oversized
streaming requests explicitly. No authentication bypass was introduced.

Unauthenticated scoped agents API returned 401. Browser sign-out returned to login;
protected-route behavior was manually checked. Cross-project/RBAC cases are covered
by the integration regression suite. HTTPS ingress itself was not deployed/tested.

## K. Observability and retention

Structured logs and protected low-cardinality metrics record HTTP/pool/admission,
jobs/queue age and workers. No tenant/session IDs become metric labels. Request
correlation is bounded to 128 characters; operations include actual worker/process/
epoch. Metrics are disabled (404) without their configured protection token.
Telemetry export has a 512-item non-blocking queue, drop accounting and five-second
shutdown join, with safe recreation after a stopped exporter. Alert delivery was not
demonstrated. Maintenance batches default to 500/max 1,000 with 30-day operational
retention, preserving active/pinned data. Evaluation/deployment history deletion is
opt-in; sessions/conversations/revisions are preserved. Raw knowledge is not age-deleted.

## L. Deployment and recovery

Locked digest-pinned Python 3.13/UV and Node 22/Next Webpack standalone images run
as non-root users. Production Compose supervises API, voice and background workers
independently with resource limits, probes, init and bounded termination. PostgreSQL
is not publicly mapped; API/dashboard host mappings are loopback. Redis/MinIO were
not introduced. Python image size remains large because of locked ML dependencies.

The one-shot migration runner serializes with a PostgreSQL advisory lock and uses
the packaged Alembic configuration. Readiness checks database, vector and schema;
liveness does not call providers. Binary backup and isolated restore scripts produce
SHA256 evidence and refuse overwriting an existing restore target. Seeded restore
tests verified version/session/conversation/vector/workflow/evaluation relationships.
Pre-M4 backup was stored outside Git/OneDrive. RPO 24 hours/RTO two hours are operator
targets, not measured guarantees. Encrypted scheduled off-host backups, cloud restore,
TLS ingress and deployed alert delivery remain deployment gates.

## M. Tests and validation

| Check | Actual result |
|---|---|
| Latest unit/integration suite | 859 passed, 7 skipped, 0 failed; 13 deprecation warnings |
| Linux strict mypy | 140 source files passed |
| Windows mypy | Blocked by Application Control for a compiled dependency; no policy bypass |
| Ruff scoped Python checks | Passed |
| Dashboard TypeScript | Passed |
| Dashboard ESLint | 0 errors; 1 pre-existing Voice effect warning |
| Python production image | Built successfully |
| Dashboard Webpack production image | Built successfully again after the final version-summary correction |
| Fresh migrations/vector and seeded isolated restore | Passed |
| Packaging smoke, refreshed images | API, dashboard, both workers healthy/non-root; fresh migrations/vector passed |
| SIGTERM smoke | API 143/1.08s, background 0/1.18s, voice 0/1.88s, dashboard 143/0.69s; idle registry stop passed |
| Focused PCM output regressions | 13 passed |
| Deterministic repeated SQL/audio integration | One test: 8 turns, 16 messages, 8 completed receipts passed |
| Production npm dependency audit | 0 vulnerabilities |
| Full npm audit | 5 high findings in development tooling; no compatible fix applied |
| Final diff check | Passed; inspected changes are scoped to pagination, version summary and acceptance documentation |
| Final real-provider repeated voice | Blocked by ElevenLabs zero credits; earlier uncertain turn unresolved |

Focused runs overlap the broad suite and are not additive totals. Earlier failing
checks led to the fixes described above; the latest broad regression is green.
An earlier eight-turn real-provider run persisted messages and received remote audio,
but its final assertion was incorrect; a subsequent uncertain turn and quota block
prevented a clean current acceptance pass. That evidence is not presented as PASS.

## N. Manual/local validation

| Workflow | Status | Evidence |
|---|---|---|
| Registration/login | PASS | Disposable real UI account and authenticated dashboard |
| Agent/configuration/publication | PASS | UI-created agent, persisted Groq configuration and published v1 |
| Groq | PASS | Actual supported account model `openai/gpt-oss-20b` requests |
| Knowledge/indexing | PASS | Real document indexed by background worker; one chunk persisted |
| RAG | PASS | Document facts reached real LLM answer; retrieval operation recorded |
| Tool binding/execution | PASS | Published calculator binding, actual call/result 351 for 27*13 |
| Session/text/persistence | PASS | Real greeting, RAG, calculator and context follow-up; persisted history |
| Inspection/evaluation | PASS | Browser history and completed one-case real RAG evaluation; SQL confirmation |
| Agent page loads | PASS | Versions, Knowledge, Tools, Voice and Overview; published summary corrected |
| Authentication | PASS at tested layers | Logout/protected route browser check; unauthenticated API 401; scoped tests |
| Current voice E2E | PARTIAL | Earlier real audio evidence; latest final gate blocked/unresolved |

Physical microphone, VAD with current physical input, speaker playback and complete
current microphone-to-speaker loop are **NOT TESTED** in this final gate. Deterministic
tests exercise runtime/PCM/transport logic but are explicitly substitutes for failure
testing, not evidence of real provider or physical voice acceptance.

Staging still needs replenished provider quota, repeated real audio including
RAG/tools/interruptions, representative provider concurrency, distributed supervisor
failure drills and actual alert delivery. Production-specific work includes TLS,
secret distribution, backup scheduling/encryption/off-host restore and capacity tuning.

## O. Remaining limitations and next actions

1. Replenish ElevenLabs credits; rerun instrumented repeated real-provider voice
   on one connection, with no competing browser STT activity. If an uncertain turn
   recurs, correlate receipt, operation, worker and audio traces before modifying code.
2. Demonstrate actual browser microphone input through STT/runtime/Groq/RAG/tools/TTS
   and speaker output, short inputs, silence, permission denial and interruption.
3. Execute staging provider/concurrency/failure/alert gates; local deterministic
   throughput is not a provider quota or production sizing result.
4. Provision TLS ingress and encrypted scheduled off-host backups; prove restore
   against deployment targets and measure achieved recovery times.
5. Hindi retrieval quality and the English embedding policy need a separate measured
   decision. Large ML image size, existing lint warning and development dependency
   advisories are explicit limitations rather than hidden green claims.

## P. Production readiness assessment

The implemented control/data-plane foundation provides durable ownership, receipts,
jobs, immutable execution boundaries, bounded resource use, actionable failure state
and operator diagnostics. Local text/RAG/tools and automated recovery checks passed.
This is not approval to describe the whole product as production-ready: the current
live voice gate is incomplete and deployment-specific security/recovery/load checks
remain. No fake transcript/audio, weakened authorization or provider-error suppression
was used to manufacture completion.
