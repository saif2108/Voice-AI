# Evidence inspection and safe diagnosis

## UI evidence map

| Evidence | Actual navigation/control | What it proves / limitation |
|---|---|---|
| Speech and conversation | Agent → Playground → Voice; `You said:` and Conversation history | Final recognized utterance/committed response. Only you can prove actual hearing. Partial STT events are not a guaranteed partial-transcript history UI. |
| Session binding/history | Sessions (`/sessions`), open Playground `?session=...`; session inspection on Sessions | Pinned agent/workflow versions, status, timestamps and persisted workflow progress/errors. Changing a selector does not repin. |
| Provider/context | Agent → Intelligence → Session → Load context evidence → expand Request | Provider/model, source IDs/revisions/selection reasons, conservative input estimate/limit/reserve. Not raw prompt or billed tokens. |
| Tool budgets/receipts | Intelligence → loaded context → Inspect execution `<turn>` | Counts/deadline, invocation ID/name/status/effect/error. Inputs/result content deliberately omitted from this inspector. For exact results use workflow/plan committed outputs, structured query output or evaluation result evidence; not a nonexistent raw-receipt button. |
| Grounding | Intelligence → Grounding and citations → Load grounding evidence → Inspect passage | Request/turn/chunk/generation and actual resolved source. API contains full quote spans/hash. A real but irrelevant excerpt does not pass question relevance. |
| Memory | Agent → Memory → Refresh memory → select row → Provenance and revisions | Origin/status/scope/current revision, explicit entry or source message; Load older revisions. Forgotten content/provenance removed, original history retained. |
| Dynamic plan | Intelligence → Session → Load session plans → select plan → Committed step results | Steps/status/outputs/revisions/current node/error; Cancel plan, Recover between steps, Save bounded replan where eligible. Does not expose private reasoning. Rejected proposals can leave no plan row. |
| Visual workflow | Workflows (`/workflows`) draft/published selector; Sessions inspection | Graph/config/validation and persisted workflow node progress. Distinct from dynamic plans. |
| Structured query | Knowledge → Structured datasets → Dataset version → Load datasets → Dataset → Typed dataset query (JSON) → Run read-only query | Actual typed result, row identities/generation/provenance digest. This diagnostic query itself is not proof the LLM called query_dataset. |
| Operations/trace | Execution (`/execution`) → Trace ID or Session ID filters; evaluation Inspect trace link | Real rag.retrieve/llm.call/tool and worker/process/epoch status/duration. Inspect metadata/error, not only HTTP 200. Caught runtime rejection may coexist with an outer successful operation; check receipt/plan/message too. |
| Feedback | Intelligence → Session → Load response feedback → Assistant response | Linked message/turn/actor/rating/reason, persistence; no policy mutation. |
| Evaluation | Evaluations → dataset → run → Full grader result; Step checks and execution evidence; Inspect persisted session / Inspect trace | Actual text runtime outcomes, constraints and failed case details, not physical audio. |
| Indexing job | Knowledge → Stored documents → status; Retry indexing / Cancel indexing when eligible | Durable queue/job/index state. Refresh or GET job for details; repeated uploads do not repair embeddings. |
| Worker/probes | Worker terminal structured logs plus CLI health module | Active process and DB lease. No dashboard worker-health page or public worker-health HTTP endpoint assumed. |

## Obtaining IDs

Agent UUID is in `/agents/<id>/...`; session UUID in `?session=`. Project ID is returned by register/login or the scoped URL in Network. Version/KB/document/job IDs come from corresponding successful Network JSON response; dataset inspector shows document/generation. Context/grounding inspector gives request/turn/chunk IDs. Evaluation gives run/results/session/trace. Do not copy Authorization headers into an evidence bundle. Do not invent a public receipt-enumeration endpoint: request receipts are inspected indirectly through evaluation constraints/operations and authorized SQL automated tests.

## Safe PowerShell GETs

Run locally; these requests only read data. Replace placeholder IDs with your own authorized records. Enter a current dashboard Bearer token privately when prompted, obtainable from your own authenticated request locally; do not send it to anyone or save it in scripts/history. Avoid `Start-Transcript`, printing headers, verbose HTTP output, or recording storage/Network headers. Token expires normally; 401 means sign in again. Clear variables after use.

```powershell
$apiBase = 'http://localhost:8000'
$projectId = '<PROJECT_UUID>'
$agentId = '<AGENT_UUID>'
$versionId = '<PUBLISHED_VERSION_UUID>'
$sessionId = '<SESSION_UUID>'
$turnId = '<TURN_UUID>'
$requestId = '<MODEL_REQUEST_UUID>'
$chunkId = '<CHUNK_UUID>'
$kbId = '<KB_UUID>'
$documentId = '<DATASET_DOCUMENT_UUID>'
$jobId = '<JOB_UUID>'
$planId = '<PLAN_UUID>'
$memoryId = '<MEMORY_UUID>'
$runId = '<EVALUATION_RUN_UUID>'
$secureToken = Read-Host 'Your local access token (private)' -AsSecureString
$tokenPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureToken)
try {
    $authHeaders = @{ Authorization = 'Bearer ' + [Runtime.InteropServices.Marshal]::PtrToStringBSTR($tokenPointer) }
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($tokenPointer)
}
function Get-AcceptanceEvidence([string]$path) {
    Invoke-RestMethod -Method Get -Uri ($apiBase + $path) -Headers $authHeaders
}
$scoped = "/v1/projects/$projectId"
Get-AcceptanceEvidence "$scoped/sessions/$sessionId"
Get-AcceptanceEvidence "$scoped/sessions/$sessionId/messages?limit=50&offset=0"
Get-AcceptanceEvidence "$scoped/agents/$agentId/versions/$versionId"
Get-AcceptanceEvidence "$scoped/agents/$agentId/versions/$versionId/knowledge-bases"
Get-AcceptanceEvidence "$scoped/agents/$agentId/versions/$versionId/tools"
Get-AcceptanceEvidence "$scoped/sessions/$sessionId/context?limit=20&offset=0"
Get-AcceptanceEvidence "$scoped/executions/$turnId"
Get-AcceptanceEvidence "$scoped/sessions/$sessionId/grounding?limit=20&offset=0"
Get-AcceptanceEvidence "$scoped/grounding/$requestId/sources/$chunkId"
Get-AcceptanceEvidence "$scoped/agents/$agentId/memories/$memoryId"
Get-AcceptanceEvidence "$scoped/plans?session_id=$sessionId&offset=0"
Get-AcceptanceEvidence "$scoped/plans/$planId/revisions"
Get-AcceptanceEvidence "$scoped/sessions/$sessionId/workflow-runs"
Get-AcceptanceEvidence "$scoped/sessions/$sessionId/feedback"
Get-AcceptanceEvidence "$scoped/execution/operations?session_id=$sessionId&limit=100&offset=0"
Get-AcceptanceEvidence "/v1/knowledge-bases/$kbId/documents?limit=50&offset=0"
Get-AcceptanceEvidence "$scoped/jobs/$jobId"
Get-AcceptanceEvidence "$scoped/evaluations/runs/$runId"
Get-AcceptanceEvidence "$scoped/evaluations/runs/$runId/results"
$queryJson = '{"operation":"sum","aggregate_column":"quantity","filters":[{"column":"warehouse","operator":"eq","value":"North"}]}'
$encodedQuery = [Uri]::EscapeDataString($queryJson)
Get-AcceptanceEvidence "$scoped/agent-versions/$versionId/datasets/$documentId/query?query_json=$encodedQuery"
# After inspection:
Remove-Variable authHeaders, secureToken, tokenPointer -ErrorAction SilentlyContinue
Remove-Item Function:\Get-AcceptanceEvidence -ErrorAction SilentlyContinue
```

Run only calls relevant to existing IDs, not the entire placeholder block blindly. Follow returned `next_offset`/`next_cursor` for complete history. Messages use `parts[].payload.text`, not a `content` field. API calls can read sensitive fictional memory/text; share only sanitized test records. Header plaintext must exist briefly for HTTP; no persistence is intended.

Liveness/readiness need no dashboard token:

```powershell
Invoke-RestMethod http://localhost:8000/v1/health
Invoke-RestMethod http://localhost:8000/v1/ready
docker compose ps postgres
Test-NetConnection 127.0.0.1 -Port 5433
# Repository root, same environment as each running worker:
uv run --no-sync python -m xymphony_runtime_worker.health voice
$LASTEXITCODE
uv run --no-sync python -m xymphony_runtime_worker.health background
$LASTEXITCODE
```

Worker probes depend on local temporary process-registration files; run inside the relevant container if workers run there. Zero is healthy, nonzero unhealthy/absent. Protected `/v1/metrics` is 404 unless separately configured with its **operator** token; never reuse/share an admin secret or weaken protection just for tests.

Cross-project check: with secondary account's token before membership is added, substitute that account's project ID and the primary session/source IDs; expect inaccessible/404. Also try primary project scope with secondary account: forbidden/not accessible. Keep resource IDs valid UUIDs; malformed IDs test validation, not tenant isolation. Same-project users may inspect authorized sessions; private memory adds caller scope.

## Live planning failure procedure

1. Record P02/P03 actual STT. Without literal `/plan ` the request is direct; absence of a plan is an activation gap, not a rejected proposal.
2. Stop voice; send P04 exact text, no workflow attached. Record session/version/intelligence policy, provider/model, trace/request/turn IDs and error.
3. In Intelligence load context/execution/plans; in Execution filter turn/session/trace. Compare model call, consumed budgets, invocations, committed messages and plan rows. `execution_control_rejected` before plan/tool execution must **not** be presented as successful planning.
4. Capture safe validation code/message from the API response and worker log; do not export private reasoning/raw prompts. If exact rejected proposal/reason is not retained, state that limitation rather than guessing malformed JSON, token truncation or a specific field.
5. Retain the uncertain receipt/evaluation failure; never auto-replay it, increase controls, remove validation or substitute a hardcoded plan to pass. Repeat only a clearly completed, harmless attempt or explicitly approved fresh diagnostic session. Physical spoken-plan and typed proposal reliability are separate evidence.

## Troubleshooting

| Symptom | Likely causes | Evidence to inspect | Safe next action | Do not change to pass |
|---|---|---|---|---|
| Connecting indefinitely | Dispatcher absent/stale lease, LiveKit room/network, mic permission | Voice error, worker probe/log, room participants | Check worker/room then Stop/Try voice again; startup bounded 60s | No fake Listening status or disabled auth |
| Microphone permission denied | Site/OS/browser permission | Browser permission and explicit UI error | Restore permission/select real mic; reconnect | No pretend capture |
| Connected but no speech | Wrong device, low signal, muted track, VAD threshold | Mic indicator, You said, UserSpeechStarted logs | Speak close to mic; verify short-input test | No random waveform or bypass VAD |
| Recognized but no response | LLM/account/budget/RAG/plan rejection, worker loss | Receipt/context/operations, error code | Diagnose exact failed boundary; fresh safe turn if permitted | No fabricated answer or control removal |
| Text but no audio | TTS credits/voice access, autoplay/mute, media error | TTS/transport trace, audio element and speaker | Enable playback; inspect quota/voice; operator fixes provider | No synthesized success flag |
| Hindi STT wrong | Wrong locale/model/account language, noise | Exact STT and pinned locale/STT model | Verify published H config and retry clearer phrase | No manual replacement of transcript as proof |
| Duplicate turn/audio | Echo/two tabs, stale worker, repeat final delivery | Turn IDs/receipts/messages/media logs | Stop extra voice connections; headphones; capture IDs | No hiding duplicates in UI |
| Incorrect tool output | Wrong operation/UUID/column/old version or LLM ignored result | Receipt status, dataset row/generation/value, plan outputs | Compare fixtures/query with actual outputs | No changing fixtures/expected sum to fit |
| execution_control_rejected | Invalid proposal/args/capability, budget/deadline; exact cause can be unknown | Procedure above | Retain failure, inspect sanitized validation; no automatic uncertain retry | No relaxed guards or hardcoded plans |
| Memory absent | Recall disabled, wrong caller/scope, candidate, delayed extraction, ineligible statement | Memory status/job/identity/context | Activate eligible candidate; use explicit UI for arbitrary fact | No uploading remembered answers to KB |
| Wrong memory revision | Unsaved correction, old session/history, stale job | Revision/source selected in manifest | Save real correction; new session; check current revision | No delete history to hide precedence issue |
| Empty RAG | Unbound/unindexed generation, lexical/semantic miss, embedding failure | Document/job, version KB association, rag.retrieve | Check pinned attachment; diagnose real embedding environment | No hash vectors or unrelated citation |
| Missing citation | Optional policy, invalid model proposal, failed quote validation | Grounding policy/manifest and rejected turn | Use K strict profile; record failure/repair evidence | No accepting unsupported paraphrase |
| Identifier changed | STT misheard query or output mutation/model behavior | Actual transcript, exact source/answer/span | Compare ASCII character-for-character; preserve failure | No Unicode normalization in expected grade |
| Indexing stuck | Background absent, cold model/download, native policy block, queue/pool | Job attempts/status, worker/DB probes, embedding error | Wait boundedly; repair approved native environment or use approved Linux workers | No repeated uploads, security bypass or fake Indexed |
| Evaluation failed | Real answer/receipt mismatch, provider error, capacity/constraint | Full grader result/steps/session/trace | Retain error; inspect actual case/config; wait for slots | No weakening grader/deleting failed runs |
| Cross-project 404 | Correct isolation or wrong IDs/scope | Account/project/resource IDs and sanitized response | Verify ownership; expected denial is PASS negative case | No forged subject or disabled RBAC |
| Worker unhealthy | Missing process, expired registration, DB unavailable, stale temp file | Probe exit/process lease/logs/readiness | Operator reuses/restarts only known idle service; preserve evidence | No duplicate dispatchers or forced state edits |

## Non-UI checks and exact regression entry points

These are **optional authorized operator regressions**, not commands the package author ran. Integration tests use a configured isolated test DB and may migrate that test DB; do not run against the development/production DB. The physical operator can initially record BLOCKED and attach the historical checkpoint evidence separately. Existing commands from root include `uv run --no-sync pytest tests/unit tests/integration -q`, `uv run --no-sync mypy`, scoped Ruff; dashboard `npx tsc --noEmit`, `npm run lint`, `npm run build -- --webpack` with dev idle. Refer to [M5 acceptance](../m5-acceptance.md) for Linux environment and preexisting Ruff findings.

Key test modules: `tests/integration/test_m5_memory.py`, `test_m5_extraction.py`, `test_m5_context.py`, `test_m5_execution_controls.py`, `test_m5_plans.py`, `test_m5_datasets.py`, `test_m5_grounding_hardening.py`, `test_m5_model_strategy.py`, `test_m5_feedback.py`, `test_m5_evaluation_scenarios.py`; `tests/unit/runtime/test_grounded_response_runtime.py`. Worker takeover, uncertain side effects, deadline/native cancellation, fault injection and safe fallback need controlled tests/operations, not unsupported UI toggles. Production checks follow [production operations](../operations.md), [deployment](../deployment.md), [backup/restore](../backup-restore.md).
