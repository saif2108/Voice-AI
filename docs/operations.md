# Operations

## Complete application stack

For local HTTP use, copy `.env.local.example` to ignored `.env.local`. Supply a
strong signing secret and the existing database credentials (do not rotate a
volume's password by changing a file). Set `DATABASE_URL` to
`postgresql+psycopg://USER:URL_ENCODED_PASSWORD@postgres:5432/DATABASE`.
This profile keeps normal authentication enabled, development routes disabled,
and all provider/voice/messaging execution disabled. It uses localhost3000/8000.
The wrapper prefers `.env.local` when present and prints the selected file.
It never edits either private file or generates credentials on startup.
To deploy production explicitly, pass `-EnvironmentFile .env.production` to
each command; local HTTP configuration does not relax production validation.

For production, configure ignored `.env.production` from `.env.production.example`.
Use real deployment secrets, PostgreSQL service hostname `postgres`, and the
browser-facing API/dashboard origins. Do not copy acceptance campaign files,
test credentials or synthetic grants into a normal deployment.

Configuration boundaries: reuse compatible provider credentials under their
canonical `GROQ_API_KEY`, `ASSEMBLYAI_API_KEY`, `SARVAM_API_KEY`, `LIVEKIT_*` and
`TWILIO_*` names only when authorized; never copy a development database URL,
customer-agent mapping, test limits, or feature-enablement flags blindly.
Compose's database URL uses `postgres:5432`; browser-facing origins must be
reachable from the browser. Production requires real HTTPS API/dashboard origins
and secure customer cookies; `.example.test` values are placeholders, not a
working deployment. The dashboard customer proxy uses internal `http://api:8000`.
All Python services consume the selected private environment file; the dashboard
receives only its API origins, not provider credentials. Twilio outbound delivery
also requires `TWILIO_API_KEY_SID`, `TWILIO_API_KEY_SECRET`, an HTTPS callback,
encryption key, destination policy and budget. Keep delivery disabled until these
are deliberately configured. Possessing credentials does not authorize calls.

Native dashboard development tooling now requires Node22.22 or newer. The pinned
Docker image supplies Node22.23.3, verified during this integration. Do not force
an ESLint major-version downgrade to hide development-only audit findings.

From the repository root (PowerShell):

```powershell
.\scripts\application.ps1 check
.\scripts\application.ps1 start
.\scripts\application.ps1 status
.\scripts\application.ps1 stop
```

`start` builds and starts the existing production Compose stack: persistent
PostgreSQL, the serialized one-shot migration runner, API, continuous voice
worker, real ClamAV scanner, background worker and dashboard. Migration failure blocks the API;
database/schema readiness blocks the workers; worker health blocks dashboard
startup. `check` validates both Compose and actual API Settings using an ephemeral
container (requires the built Python image), without database/provider requests.
`start` builds images, validates Settings, then starts services without rebuilding.
Missing application configuration fails before application services start. `stop` retains
containers, database and model-cache volumes; never use `down --volumes` on data
you need. A dedicated `xymphony-app` Compose project avoids commandeering the
acceptance services. Inspect existing listeners before starting (defaults3000/8000).
`API_PORT` and `DASHBOARD_PORT` can select other loopback host ports; update the
public API/customer/CORS origins consistently. The migration service builds the
shared Python image once; API and workers reuse it instead of racing concurrent
builds of the same tag. The first locked ML dependency/image build can be large;
ordinary unchanged restarts reuse the image and persistent data/signature caches.

The same commands without the wrapper are:

```powershell
$env:XYMPHONY_ENV_FILE = '.env.production'
docker compose --project-name xymphony-app --env-file .env.production -f docker-compose.production.yml up --build --detach --wait --wait-timeout 600
docker compose --project-name xymphony-app --env-file .env.production -f docker-compose.production.yml stop
```

LiveKit is an independently configured deployment, not provisioned by this
Compose file. Use the existing local server for native development or a secured
reachable LiveKit deployment for containers. Its networking, credentials and
browser WebRTC reachability must be configured before live voice testing.
`LIVEKIT_URL` is used by servers/workers; optional `LIVEKIT_PUBLIC_URL` is the
browser-reachable WebSocket origin (WSS required in production). Neither setting
causes an availability/provider request during configuration validation.
Do not use a container's `localhost` as the address of another container.

Redis is not used by the Python session/job/lease implementation, which uses
PostgreSQL. It is needed only if the chosen LiveKit deployment itself uses Redis;
do not add a second unused application queue. Malware scanning uses the managed
`scanner` service with `CLAIM_SCANNER_HOST=scanner` and port3310. It retains vendor
definitions in a volume and exposes no host port. First startup can take several
minutes to download/load definitions; the background worker waits for its real
daemon probe. Evidence remains quarantined if scanning fails. The limited
acceptance scanner is NOT used. Model-cache preparation, LiveKit provisioning and
scanner signature availability are deployment prerequisites, not features proved
by an API200.

The dashboard image preserves the monorepo shared voice catalogue and standalone
server layout. Its public API origin remains fixed at build time; the server-only
`CUSTOMER_API_INTERNAL_BASE_URL=http://api:8000` reaches that API over Compose's
private network. Cookies, Origin, CSRF, claim context and SSE cursors retain their
existing forwarding rules; staff bearer credentials never cross this proxy.

Staff use **Claims** (`/claim-management`) under the existing dashboard shell and
project JWT/RBAC. Search by reference/customer name and status filters operate on
the whole authorized project before pagination. Staff registration, agent
configuration, revisions, call/link management, documents and lifecycle controls
reuse existing services. Customers use only `/claims/access` and `/claims/current`
with claim-scoped cookie/CSRF authorization. Configure `CUSTOMER_VOICE_VERSIONS`
to an existing published claims-agent version per project; no acceptance arming
or fixture route belongs in normal startup. Publication/provider calls remain
operator-authorized operations. Customer confirmation, staff completion and
insurer submission remain different actions.

Normal `--serve` workers remain running between customers. Renewable leases,
idle-participant timeout and authorization checks remain; there is no acceptance
campaign or one-session/five-minute fixture limit in these entrypoints. A new
intake after a completed conversation uses the supported customer preparation
action, never resets a terminal runtime, and preserves saved messages/form data.
Live multi-turn audibility still requires separately authorized device/provider
acceptance; Compose validation and unit tests do not establish it.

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
