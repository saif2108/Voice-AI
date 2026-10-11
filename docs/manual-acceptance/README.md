# M4 + M5 manual voice acceptance

Implementation baseline: `6bd5d95596454b79f3c9cee2bdea26adf8f84b7f`, inspected 2026-10-11. This package is a test plan, **not test execution evidence**. Every scorecard entry starts NOT RUN. The human operator must hear the speakers and supply real microphone input; received PCM, text evaluations and a rendered microphone icon do not prove physical voice acceptance.

## Start here

1. Read [setup-guide.md](setup-guide.md); prepare the six reusable agents and fictional [fixtures](fixtures/README.md).
2. Keep [diagnostics.md](diagnostics.md) open; record IDs and collect screenshots without tokens.
3. Execute [voice-test-plan.md](voice-test-plan.md) in its suite order. Record outcomes in [acceptance-checklist.md](acceptance-checklist.md).
4. Review [traceability-matrix.md](traceability-matrix.md) for UI/API/internal/production distinctions. Use [test-cases.json](test-cases.json) for a spreadsheet/importable representation of the same cases.
5. Preserve failures and evidence before retrying. Use [evidence-template.md](evidence-template.md) outside Git for actual local results. Never commit credentials or private transcripts.

Allow **45–75 minutes setup plus 3–4 hours manual execution**, split into two sittings. Provider quotas, cold indexing, advanced drills and production checks can extend this. Tests requiring fault fixtures or production infrastructure cannot be completed by speaking ordinary phrases.

The package contains **95 cases** (50 physical or mixed voice cases) across 11 suites, **85 feature entries**, and **eight uploadable fixtures**. The remaining cases cover UI, read-only API, live text-provider, controlled automated or production checks. These are test definitions, not completed tests.

Maintainers can run `uv run --no-sync python docs/manual-acceptance/validate-package.py` to check links, coverage, blank statuses, fixtures, canonical schemas, scenarios and UI labels without contacting services. [build-package.py](build-package.py) regenerates tables/JSON from [cases-source.txt](cases-source.txt) and resets the packaged blank scorecard: keep actual results outside Git before using it. Neither helper runs the application acceptance tests.

## Historical evidence and open gates

The latest [M5 acceptance](../m5-acceptance.md) / [progress](../m5-progress.md) reports record 1001 passed, 7 skipped, zero failed; strict Linux mypy passed 165 files; SQL grounding regressions and two live Groq extractive-grounding runs passed. Calculator/dataset execution passed. **One latest live plan failed `execution_control_rejected` before plan/tool execution; its exact proposal was not retained.** Do not infer a specific invalid field or call the gate resolved because an earlier plan passed. M5 remains PARTIAL.

[M4 acceptance](../m4-acceptance-report.md) contains earlier results and a historical ElevenLabs quota block. Later generated-audio provider tests do not replace current physical acceptance. Windows embedding initialization has encountered Application Control blocking SciPy `_ni_label`; Linux real pinned BGE embeddings were validated. Do not weaken host security or use synthetic/hash embeddings to produce green results. Current provider credit/access must be checked, not assumed from historical evidence.

## Environment prerequisites

- Real Chrome/Edge, working microphone/headphones, localhost or HTTPS secure origin. Avoid the Codex in-app microphone limitation; only one voice connection while testing shared provider quota.
- Existing Docker pgvector development service on host **5433**, API **8000**, dashboard **3000**. Native Windows PostgreSQL **5432** is separate. Check listeners before starting duplicate processes; a Next process choosing 3001 might be unrelated.
- Root `.env` or injected settings: `DATABASE_URL`, `POSTGRES_PORT`, `AUTH_JWT_SECRET`; enabled Groq/voice configuration, `GROQ_API_KEY`, `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`, `ASSEMBLYAI_API_KEY`, `ELEVENLABS_API_KEY`, `ELEVENLABS_VOICE_ID` or published accessible voice reference. Keys belong on the server, never agent JSON.
- Background worker for indexing, memory extraction and evaluations; voice dispatcher for LiveKit sessions; external LiveKit/STT/LLM/TTS accounts with capacity and credits. API readiness alone does not test them.
- Locked Python workspace dependencies and dashboard npm dependencies already installed. Use approved Linux execution if Windows native dependencies remain blocked. No automatic Linux setup or security-policy bypass is included here.

The author did **not** start services, migrate, upload, create accounts or change DB/config during package creation. The following are operator startup instructions, only if services are absent. From the actual repository root in separate PowerShell terminals:

```powershell
Set-Location 'C:\Users\mdsai\OneDrive\Desktop\Xymphony voice\Xymphony-Voice'
docker compose ps postgres
docker compose up -d postgres   # only if needed; existing Compose configuration
```

```powershell
Set-Location 'C:\Users\mdsai\OneDrive\Desktop\Xymphony voice\Xymphony-Voice'
uv run --no-sync uvicorn xymphony_api.main:app --host 127.0.0.1 --port 8000 --reload
```

```powershell
Set-Location 'C:\Users\mdsai\OneDrive\Desktop\Xymphony voice\Xymphony-Voice'
uv run --no-sync python -m xymphony_runtime_worker.background
```

```powershell
Set-Location 'C:\Users\mdsai\OneDrive\Desktop\Xymphony voice\Xymphony-Voice'
uv run --no-sync python -m xymphony_runtime_worker.main --serve
```

Dashboard terminal:

```powershell
Set-Location 'C:\Users\mdsai\OneDrive\Desktop\Xymphony voice\Xymphony-Voice\apps\dashboard'
npm run dev -- --webpack -p 3000
```

```powershell
Invoke-RestMethod http://localhost:8000/v1/health
Invoke-RestMethod http://localhost:8000/v1/ready
Test-NetConnection 127.0.0.1 -Port 5433
```

Readiness requires current head `0030_response_feedback` and vector. If it fails, stop setup and use [operations](../operations.md); schema repair is a separate operator decision, not a manual acceptance shortcut. No migration or destructive reset is part of this package. Dashboard public API base comes from `NEXT_PUBLIC_API_BASE_URL` with `http://localhost:8000` fallback; production substitution occurs at build time. Rebuild/restart appropriately if the operator changes public configuration.

OneDrive can cause UV hardlink errors and `.next` EPERM. Use approved dependency installation with `UV_LINK_MODE=copy` if needed; avoid production builds while dev writes `.next`. Do not delete user data or disable Application Control.

## Evidence and safety

For each test record baseline commit, timestamp, browser, account label, project/agent/version/session IDs, exact transcript (including punctuation), assistant message ID/text, request/turn/trace IDs, model manifest, receipts/source generations, error code and whether you actually heard audio. ID references are not credentials. Screen recordings should exclude Authorization headers, storage tokens and provider keys.

Use fictional local workspaces. No HTTP tool endpoints are approved by this package. Do not send email, purchase, invoke write webhooks, force a crash during external actions, change allowlists, relax controls, or automatically replay an uncertain receipt. Delete only a deliberately empty disposable KB/workflow when a case explicitly calls for it. Preserve all useful failed evidence and referenced versions. All remaining cleanup is optional after acceptance; do not reset the database.

## Completion rule

Required physical English/Hindi, grounded RAG, real tool receipt, durable memory, repeat/interruption/recovery/version tests must be executed with evidence. Explicit planning must either pass live regression with durable steps or remain an open blocker. A natural-language voice planning activation gap must be recorded separately; typed `/plan` success is not physical voice planning success. Missing UI controls and unavailable safe fault fixtures are BLOCKED/NOT APPLICABLE with reasons, not PASS. Production certification remains separate.
