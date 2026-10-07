# M4 implementation checkpoint

Starting baseline: `fd5a78345f2a6f1b207356f19a548b940f42b5c5`, clean `main`.

## Configuration and worker foundation

- Typed environment selection; production requires explicit database configuration,
  HTTPS CORS origins, a JWT signing secret of at least 32 characters and credentials
  for enabled providers. Disable voice explicitly when its providers are unavailable.
- Development routes are disabled outside development; enabling them in production
  fails configuration validation.
- PostgreSQL defaults: five persistent connections plus five overflow, five-second
  checkout/connect deadlines, 15-second statement timeout and three-second lock timeout.
  These are per-process budgets, not a recommendation to increase PostgreSQL connections.
  No forced pool recycle: pre-ping detects stale connections without periodic churn.
- Liveness reports `database=not_checked`; readiness checks connectivity, vector and
  schema compatibility. Neither probe calls external providers.
- API lifespan owns engine disposal. Recursive provider parameter credential rejection;
  validation responses omit input values; unexpected provider errors use a safe message.

Configuration additions are `CORS_ORIGINS` (JSON array), `VOICE_ENABLED`,
`ENABLED_LLM_PROVIDERS` (JSON array), `DEV_ROUTES_ENABLED`, `DB_POOL_SIZE`,
`DB_MAX_OVERFLOW`, `DB_POOL_TIMEOUT`, `DB_CONNECT_TIMEOUT`,
`DB_STATEMENT_TIMEOUT_MS`, `DB_LOCK_TIMEOUT_MS`.

## Validation so far

- API/contracts unit tests: 98 passed.
- Health integration tests on the isolated `xymphony_test` database: 2 passed.
- API/contracts/provider unit tests: 174 passed.
- Runtime and worker unit tests: 363 passed.
- Realtime/worker/API unit tests: 141 passed.
- Focused simultaneous-claim, takeover, capacity/drain and RAG integration: 6 passed.
- Text/workflow/session/deployment/fencing/health integration: 23 passed.
- Mypy cannot start: Windows Application Control blocks the compiled `base64`
  import used by mypy IPC. No security-policy bypass attempted.
- Initial `uv run` syncing encountered Windows OneDrive hardlink error 396;
  existing environment works with `uv run --no-sync`.
- Broad API Ruff check found two existing overlong router declarations in agents/tools.

## Worker foundation

Migration `0014_worker_fencing` adds process registrations and assignment generations.
The dispatcher has a process heartbeat, capacity bound, bounded polling, supervised
session heartbeat, a process drain controller and no permanent completed-room map.
Scoped persistence adapters enforce ownership in the transaction containing the write;
workflow checkpoints use the same guard. Dispatch/audio boundaries check ownership.
Voice exchange persistence is atomic; HTTP history no longer holds its connection
across provider calls. External side effects remain potentially uncertain after a crash.

## Turn/publication foundation

Migration `0015_turn_receipts` adds durable turn identity and a partial unique index
allowing only one accepted/running turn per session. Text `Idempotency-Key` replay
returns the stored completed answer; mismatched input and unresolved execution return
409. Voice speech turns use the same boundary. Exchange persistence and completed
receipt commit together. Failed interrupted running turns are uncertain, never
automatically replayed. Expired active receipts transition to uncertain on admission.

Worker retirement now preserves assignment generations (`SET NULL` owner FK).
Draft edits and association mutations serialize against publication. Groq validation
uses the pinned model and releases the transaction before calling the provider.
Published tool definitions cannot be edited/deleted. Owner removal/demotion shares
an organization lock.

Failure injection found and fixed an HTTP success-after-persistence-failure defect:
the handler now checks the retained terminal turn, not a cleared current-turn pointer.

Validation: 308 runtime/control-plane regression tests passed; seven focused turn
receipt/workflow tests passed after fixing the discovered defects; six concurrent
publication/receipt/fencing tests passed. These are overlapping runs, not additive counts.

## Durable jobs, resources and retrieval

Migrations 0016–0021 add PostgreSQL job leases/checkpoints, indexing generations,
provider admission, required-knowledge configuration, authentication admission and
operation worker context. Upload/reindex enqueue durable work. Independently
supervised consumers atomically publish a fenced completed generation; failed
reindex preserves existing usable knowledge. Evaluation checkpoints use turn
receipts and never automatically replay uncertain provider/tool execution.

Shared provider admission uses credential fingerprints, finite leases, deadlines,
rate-limit cooldown and explicit release. HTTP bodies/uploads, project knowledge,
queued jobs, workflow graphs, tool results, runtime queues and conversation context
are bounded. Production publishing rejects disabled providers. Explicit published
LLM/STT models now take precedence over old environment model overrides.

Embedding initialization is single-flight; CPU work and retrieval have separate
bounded admission. Provider awaits do not retain bootstrap/history SQL transactions.
Required knowledge fails closed before an ungrounded answer; optional knowledge
reports honest degradation. Management lists expose bounded pages with stable
tie-break ordering. Retention is bounded and preserves pinned/active state;
evaluation/deployment-history deletion remains opt-in.

## Operations and evidence (2026-10-07)

- Structured logs and protected low-cardinality metrics; bounded asynchronous
  telemetry exporter with drop accounting and shutdown bounds.
- Locked, digest-pinned non-root Python and standalone Next images; independent
  API/voice/background supervision, health checks, resource and shutdown limits.
- One-shot serialized migration runner supports non-editable packaged installs.
- Backup/isolated restore scripts and a seeded restore regression verify published
  versions, sessions, conversations, knowledge vectors, workflows and evaluations.
- Latest completed broad run: **859 passed, 7 skipped**, no failures. Subsequent
  focused publication/model/drain run: 19 passed; pagination: 2 passed; repeated
  SQL/audio integration: 1 passed. Counts overlap and must not be added together.
- Linux strict mypy: 140 source files passed. Windows mypy remains blocked by
  Application Control; no policy bypass. Dashboard lint: zero errors, one existing
  voice-page effect warning; TypeScript passed. Docker Webpack build passed.
- Packaging smoke: fresh disposable database at head/vector, API readiness,
  dashboard standalone, non-root users, both worker registration probes and idle
  SIGTERM cleanup passed. Workers exited 0; Uvicorn/Next exited expected SIGTERM
  code 143. The test never contacted providers or modified development data.
- Local deterministic load harness measured HTTP concurrency, ledger capacity,
  queue limits, consumers/evaluations, CPU/RSS/pool and actual 5,000-vector query
  plans. This is not a production or real-provider concurrency guarantee.

## Actual product verification and remaining gates

Browser registration, Groq model discovery, agent configuration, knowledge text
ingestion, tool creation/association, publication, session creation, real normal/RAG/
calculator responses and persisted follow-up history were verified. Model used:
**Groq openai/gpt-oss-20b**. Retrieved document facts were ORCHID-FJORD-M4-739 and
03:17 UTC; SQL operation metadata confirmed retrieval and calculate execution.

Live audio testing exposed and fixed admission hiding the TTS audio resolver,
unbounded burst scheduling, oversized PCM frames and duplicate final audio. Eight
real provider turns previously reached persisted responses and remote audio, but
the complete latest test has not passed: an intervening uncertain turn remains
unexplained, and the next attempt failed generating input speech because ElevenLabs
returned quota_exceeded with zero remaining credits. Further paid attempts stopped.
Quota errors are now actionable/non-retryable; deterministic burst/PCM/SQL tests
passed. **Current voice acceptance is partial, not a completed microphone loop.**

Final local checks include current-source container startup/shutdown, dashboard
production build/type checking/lint, five agent page pagination consumers and
logout/protected-route behavior. Both development workers were restarted from the
current source after confirming no active assignments/jobs; readiness and both
worker health probes passed. The Overview version summary now accurately shows
the published version when there is no draft. Detailed evidence and remaining
acceptance gates are recorded in `m4-acceptance-report.md`.

Real repeated voice acceptance requires replenished provider quota, then diagnosis
of any recurrence of the uncertain turn. TLS routing,
encrypted off-host scheduled backups and representative staging/provider load
remain deployment gates; local tests do not prove them provisioned.
