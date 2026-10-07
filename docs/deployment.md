# Deployment

M4 packaging uses independently supervised API, dashboard, voice worker and background
worker services, PostgreSQL/pgvector and external LiveKit Cloud/provider APIs.
See [production architecture](production-architecture.md) for execution guarantees.

## Prepare

Copy `.env.production.example` to an untracked deployment environment file and supply
real credentials using deployment tooling. Set `DATABASE_URL` to the Compose
`postgres` service, not `localhost`; URL-encode password characters. Supply explicit
HTTPS browser/API URLs and an operator metrics token. Terminate HTTPS through a
reverse proxy: Compose publishes API/dashboard only on loopback. Set proxy limits
consistently with the 12 MiB request/10 MiB file limits and restrict metrics access.

```powershell
$env:XYMPHONY_ENV_FILE = 'C:/private/xymphony.env.production'
docker compose --env-file $env:XYMPHONY_ENV_FILE -f docker-compose.production.yml config --quiet
docker compose --env-file $env:XYMPHONY_ENV_FILE -f docker-compose.production.yml build
```

Python and Node base images and uv are pinned to verified digests. Python uses the
frozen uv lock; dashboard uses npm ci and the pinned Next version with Webpack
standalone output. Application services run without root. Python images currently
include upstream locked CUDA/Torch packages even for CPU operation, so allow substantial
build disk/download space. The English embedding model has a pinned commit and a
persistent cache; first use may download it. Bake/warm the cache before admitting
knowledge-dependent traffic. A cold container build is not an external model smoke test.

## Rollout order

1. Verify an off-host backup and rehearse restoration to a fresh isolated database.
2. Start PostgreSQL and wait for `pg_isready`.
3. Run **one** migration service. Its advisory lock refuses a racing migration runner.
4. Verify the expected revision and vector, then start API and check `/v1/ready`.
5. Start voice/background workers and confirm their lease health checks.
6. Start dashboard built with its public API URL. Exercise authenticated text, upload,
   grounded RAG, tools and voice with the actual deployment provider accounts.

```powershell
docker compose --env-file $env:XYMPHONY_ENV_FILE -f docker-compose.production.yml up -d postgres
docker compose --env-file $env:XYMPHONY_ENV_FILE -f docker-compose.production.yml run --rm migrate
docker compose --env-file $env:XYMPHONY_ENV_FILE -f docker-compose.production.yml up -d api voice-worker background-worker dashboard
```

Readiness checks exact schema compatibility. Deploy application and worker code that
supports the new schema together. Automatic migrations from API replicas are disabled.
Back up before upgrade; never automatically downgrade or destroy a failed database.
The migration service logs the applied revisions. See [failure recovery](failure-recovery.md).

Resource limits and process capacities are defaults to validate under your workload.
Scale workers only within summed PostgreSQL/provider account budgets. `docker compose
stop` delivers graceful signals before its timeout; forced kill relies on lease recovery.
This single-host Compose setup does **not** prove high availability or zero-downtime
rolling rollout. Use a load balancer, independently warmed replicas and a validated
compatible schema rollout before making those claims.

Production dependency audit is separate from full development-tool audit; see the M4
validation report for measured build/test results and remaining security advisories.
