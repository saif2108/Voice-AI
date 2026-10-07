# Operations

## Configuration and startup

Settings load from injected environment variables, with repository `.env` for local
development. `XYMPHONY_ENV` is development/test/production. Production requires an
explicit PostgreSQL URL, JWT secret of at least 32 characters, explicit HTTPS CORS
origins and credentials for enabled providers. Disable voice explicitly when its
LiveKit/STT/TTS credentials are unavailable. Development routes cannot be enabled
in production. Never put credentials in agent/tool/provider JSON or committed files.

Local PostgreSQL/pgvector is the existing Compose `postgres` service on host **5433**.
Native Windows PostgreSQL on 5432 is a different service. API is 8000; dashboard is
3000. Check an existing listener before starting duplicates; Next may otherwise
choose 3001. Use `npm run dev -- --webpack` for this Windows workspace.

From the repository root, separate PowerShell terminals:

```powershell
docker compose up -d postgres
uv run --no-sync python -m xymphony_api.migrate
uv run --no-sync uvicorn xymphony_api.main:app --host 127.0.0.1 --port 8000 --reload
uv run --no-sync python -m xymphony_runtime_worker.main --serve
uv run --no-sync python -m xymphony_runtime_worker.background
```

Dashboard terminal:

```powershell
Set-Location apps/dashboard
npm run dev -- --webpack
```

Install dependencies first with `uv sync --frozen` and dashboard `npm ci`. OneDrive
can reject hardlinks; use `$env:UV_LINK_MODE='copy'` before syncing, or `--no-sync`
when reusing an installed environment. Do not disable Windows security policies.
If running Alembic directly, run from `apps/api` (`uv run --no-sync alembic upgrade
head`); the one-shot runner resolves its own absolute configuration directory.

Dashboard `NEXT_PUBLIC_API_BASE_URL` is substituted at build time, falling back to
`http://localhost:8000`. Set it to the public API HTTPS URL **before** the production
Next build. It is public configuration, never a place for secrets. Authenticated
browser requests use the existing JWT/RBAC path.

## Probes and incidents

`GET /v1/health` checks liveness only. `GET /v1/ready` checks PostgreSQL, the exact
supported Alembic head and vector. Neither probe checks third-party providers.
A healthy API does not prove voice workers or provider accounts are healthy.

`GET /v1/metrics` is 404 unless `METRICS_TOKEN` is configured; use an operator-only
Bearer token and restrict access at the reverse proxy. Scrape **each** process/API
instance; process duration/admission counters are local while ledger gauges are
shared PostgreSQL observations. Do not sum duplicate database gauges across replicas.
Logs are structured JSON with safe correlation identifiers. SQL parameter hiding
and error envelopes prevent raw credential/input disclosure.

Inspect job status with `/v1/projects/{project}/jobs/{job}`. Cancel with `POST
.../cancel`; explicitly retry a terminal failed job with `POST .../retry`. A document's
response includes its latest job, indexing state and active generation. Evaluation
run polling reports durable state. Inspect session execution at
`/v1/projects/{project}/execution/operations` with bounded filters/limits.

Alert on stale registrations, expired assignments, oldest queued age, queued/failed
job growth, provider slot saturation, admission rejection, telemetry drops and pool
pressure. Operation duration exposition is sum/count, not a claimed percentile
histogram. Measure percentiles separately using the benchmark harness.

## Retention

Run `uv run --no-sync python -m xymphony_api.maintenance` from an operator scheduler
(e.g. a supervised hourly task). Each transaction deletes at most 500 records per
category, hard maximum 1,000. Default operational retention is 30 days for traces,
terminal jobs and expired registrations. Expired admission buckets/slots/cooldowns
are bounded cleanup. Active assignments are protected. Expired active receipts are
marked uncertain, never deleted/replayed.

`EVALUATION_RETENTION_DAYS` and `DEPLOYMENT_REVISION_RETENTION_DAYS` are opt-in,
disabled by default because deleting audit/rollback history is a product decision.
Evaluation cleanup removes terminal runs/results but preserves their sessions and
conversations. Deployment cleanup holds the deployment lock, preserves ten recent
revisions, the current version and versions used by sessions. Knowledge, embeddings,
versions and conversations have no age-deletion policy.

No automated off-host backup or alert delivery service is provisioned by this repo.
Configure those deployment responsibilities using the [recovery runbook](backup-restore.md).
