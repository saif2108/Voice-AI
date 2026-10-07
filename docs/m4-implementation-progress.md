# M4 implementation checkpoint

Starting baseline: `fd5a78345f2a6f1b207356f19a548b940f42b5c5`, clean `main`.

## Configuration and worker foundation (in progress)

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

Remaining implementation: full worker failure/kill/drain acceptance, durable turn admission
and atomic persistence, PostgreSQL indexing/evaluation jobs, shared admission budgets,
RAG generations/performance, observability/retention/deployment/recovery, and full
failure/concurrency/load acceptance. This checkpoint does not claim M4 completion.
