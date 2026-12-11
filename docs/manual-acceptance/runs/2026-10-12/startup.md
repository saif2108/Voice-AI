# Current Windows PowerShell startup

Use separate terminals for long-running services. Existing services are running; reuse them. The API/background/voice services currently use existing Linux image `xymphony-python:m4` because native Windows PyTorch DLL loading is blocked. The helper does not install, pull/build images, download models, run migrations or change `.env`. Required existing cache: `$env:USERPROFILE\.cache\huggingface`, including pinned BGE revision `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`.

## 1. Docker Desktop and PostgreSQL

From repository root:

```powershell
Set-Location 'C:\Users\mdsai\OneDrive\Desktop\Xymphony voice\Xymphony-Voice'
docker info
# If Docker Desktop is not already running:
Start-Process "$env:ProgramFiles\Docker\Docker\Docker Desktop.exe" -WindowStyle Hidden
# Wait until docker info succeeds, then:
$env:POSTGRES_PORT = '5433'
docker compose up -d postgres
docker ps --filter name=xymphony-postgres
docker exec xymphony-postgres pg_isready -U xymphony -d xymphony
Test-NetConnection localhost -Port 5433
docker exec xymphony-postgres psql -U xymphony -d xymphony -c "SELECT version_num FROM alembic_version; SELECT extversion FROM pg_extension WHERE extname='vector';"
```

Compose contains only the PostgreSQL dependency; LiveKit is the configured remote service, not another local Compose service. Expected DB port5433, Alembic0030, vector available. Leave native Windows PostgreSQL5432 alone. No migrations are needed for the verified current database. Database/provider/auth credentials remain in the existing root `.env`; never print its contents.

## 2. API — terminal A

```powershell
Set-Location 'C:\Users\mdsai\OneDrive\Desktop\Xymphony voice\Xymphony-Voice'
.\scripts\start-local-python.ps1 -Service api
```

API binds only host127.0.0.1:8000. Container bootstrap reads root `.env` and changes only the process's localhost DB hostname to `host.docker.internal`, retaining5433. Existing matching container is reused; the command follows logs if already running. Ctrl+C when following existing logs does not stop the container. To deliberately stop/restart, coordinate idle sessions/jobs first.

## 3. Background worker — terminal B

```powershell
Set-Location 'C:\Users\mdsai\OneDrive\Desktop\Xymphony voice\Xymphony-Voice'
.\scripts\start-local-python.ps1 -Service background
```

Required for actual document indexing, memory extraction and evaluation jobs. It shares the DB/model cache/source and has no HTTP listener.

## 4. Voice dispatcher — terminal C

```powershell
Set-Location 'C:\Users\mdsai\OneDrive\Desktop\Xymphony voice\Xymphony-Voice'
.\scripts\start-local-python.ps1 -Service voice
```

Required for manual voice acceptance. Root configuration must provide enabled voice, LiveKit URL/key/secret, AssemblyAI key, ElevenLabs key/permitted default voice and Groq key. Presence/health does not prove external provider access. Worker creates session processes when authorized voice sessions are prepared; there is no second manually started per-agent worker.

## 5. Dashboard — terminal D

```powershell
Set-Location 'C:\Users\mdsai\OneDrive\Desktop\Xymphony voice\Xymphony-Voice\apps\dashboard'
$env:NEXT_PUBLIC_API_BASE_URL = 'http://localhost:8000'
npm run dev -- --webpack --port 3000
```

Reuse the existing3000 process; do not start a duplicate. Dependencies are already installed. Webpack is the current Windows/OneDrive configuration. `app/lib/api.ts` reads `NEXT_PUBLIC_API_BASE_URL`, defaulting to `http://localhost:8000`; Next embeds public configuration in client bundles, so set it before starting/building. A browser must reach that URL; the internal Docker hostname is not the dashboard API URL. Do not run a production build into a running dev server's `.next`; validation used a separate temporary source copy and existing node_modules.

## 6. Verification — short-lived terminal E

```powershell
Set-Location 'C:\Users\mdsai\OneDrive\Desktop\Xymphony voice\Xymphony-Voice'
(Invoke-WebRequest 'http://localhost:8000/v1/health').StatusCode
(Invoke-WebRequest 'http://localhost:8000/v1/ready').StatusCode
(Invoke-WebRequest 'http://localhost:3000/login').StatusCode
.\scripts\start-local-python.ps1 -Service background -Check
.\scripts\start-local-python.ps1 -Service voice -Check
```

Expected HTTP200 and worker exit0. Dashboard http://localhost:3000/login; API docs http://localhost:8000/docs. Use normal Chrome/Edge for microphone permissions.

## Indexing failure diagnostics

Use the owning account's current bearer token privately; `Read-Host -MaskInput` is PowerShell7, not Windows PowerShell5.1. This prints only safe persisted job details, never the token. The historical generic error has no retained traceback.

```powershell
# Prefer the dashboard Knowledge job controls; API equivalent:
$taskBearer = Read-Host 'Current owning-account bearer token' -MaskInput
$taskHeaders = @{ Authorization = "Bearer $taskBearer" }
$taskProject = '<actual owning project UUID>'
$taskJob = '01d518be-ce91-40a4-876c-37752baaf867'
Invoke-RestMethod "http://localhost:8000/v1/projects/$taskProject/jobs/$taskJob" -Headers $taskHeaders |
    Select-Object id,kind,status,attempt,max_attempts,error_category,checkpoint
Remove-Variable taskBearer,taskHeaders
# Safe classified new-worker logs:
docker logs --tail 100 xymphony-dev-background-linux
# Read-only native dependency reproduction (expected Windows policy failure):
.\.venv\Scripts\python.exe -c "import torch"
```

Do not bulk retry, manually edit rows, delete generations or reset DB. For old user documents, sign in as their owner, confirm the working Linux background worker, then use the supported Retry indexing control only for the chosen failed job. The setup accounts cannot legitimately access those original user records. Windows-native repair requires approved DLL/runtime policy remediation by the machine administrator; no security protection was disabled in this run.
