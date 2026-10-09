# M5 implementation checkpoint

M5 is **in progress**, not complete. This file records executed validation, not
an assertion that all intelligence policies are already enforced.

## Context and identity foundation (0022)

- Optional, immutable, schema-versioned intelligence policy is part of the
  AgentVersion hash. Legacy versions retain their original hashes and estimator.
- Draft creation inherits the latest published intelligence policy unless the
  request explicitly supplies one. Published policies cannot be patched.
- Authenticated Playground sessions receive a server-assigned project/actor
  subject. Anonymous and older sessions remain session scoped. Clients cannot
  submit a subject ID. Verified external caller identities are not yet supported.
- Text and voice use the same context assembler and SQL summary repository.
  Production history reads remain bounded to 200 messages. Summary catch-up
  reads oldest uncovered committed messages in bounded batches and advances
  coverage only after successful generation and persistence. Large backlogs
  fail explicitly after four batches and can continue on a later turn.
- Opted-in context budgeting estimates UTF-8 bytes with a safety margin; this is
  conservative estimated usage, **not provider token accounting**. It includes
  schemas, argument/result exchanges, protocol overhead, and output reservation.
  Effective reservation is the larger of policy reserve and configured output.
- Required knowledge cannot be soft omitted. Incomplete/orphan tool exchanges
  are rejected. Evidence is marked as untrusted user data for opted-in policies.
- Short fenced SQL transactions persist content-free manifests. Inspection API:
  `GET /v1/projects/{project}/sessions/{session}/context?limit=20&offset=0`.
  Project/session/version scope is checked at storage and inspection boundaries.
  Manifest request IDs correlate with model provider operation IDs. Knowledge
  source entries identify retrieved chunks and documents; generation/span
  citations remain work for M5.6.
- Dashboard Intelligence tab edits context policies on drafts (or creates a
  new draft) and inspects persisted session manifests with bounded pagination.

## Executed validation

- Full local unit/integration run: **873 passed, 3 skipped, 4 provider-marked
  tests deselected**. Provider tests were not run by this command.
- Subsequent source-ID and request-ID changes: focused runtime/M5 integration
  **293 passed**. Final source-count checks: **11 passed**.
- Strict mypy: 143 source files passed.
- Scoped Python Ruff lint passed. Repository-wide lint/format also inspected:
  baseline issues exist in older migrations/tests; unrelated files not reformatted.
- Dashboard ESLint: zero errors, one existing Voice page effect warning.
- Dashboard TypeScript and Webpack production build passed.
- Disposable DB migration tests cover fresh schema and existing baseline
  upgrade. Local development DB backed up outside the repository before additive
  upgrade from 0021 to **0022_intelligence_context**, confirmed at head.
- Browser: saved context policy, refreshed and confirmed persistence, published
  v2, created a session pinned to it, received a real Groq response using
  `openai/gpt-oss-20b` with the document identifier and maintenance time, then a
  calculator result. SQL traces show `rag.retrieve` with one matching chunk,
  successful `tool.execute` for `calculate`, and subsequent model generation.
- Browser context inspector loaded three persisted manifests. SQL inspection
  found zero manifests containing the document identifier. Physical microphone
  acceptance has **not** been repeated for M5.

## Explicit memory foundation (0023)

- SQL tables: memory items, revisions, provenance sources, and lifecycle events.
  Caller subjects reuse 0022. No separate semantic index is needed for bounded
  explicit preferences; recall uses relational scope filters and simple-language
  lexical ranking. Semantic embeddings are not implemented or claimed.
- Authenticated actor-private CRUD/inspection under
  `/v1/projects/{project}/agents/{agent}/memories`. Revisions use optimistic checks
  and row locks. Create serializes project quota and key checks. A forgetting
  tombstone prevents re-creating the same scoped key. Forgetting clears all
  revision content and message provenance links and invalidates scoped summaries.
  Transcript retention is separate; original conversation messages are retained.
- Both production bootstraps inject the SQL store only for pinned enabled memory
  policies. Recall revalidates the session, actor, subject, and published policy;
  query rows, text size, result count, SQL statement time, and stage time are bounded.
  Anonymous callers fall back to session scope. No cross-agent sharing or cache.
- Context manifests record selected memory IDs and revisions, and operation
  traces record counts without raw memory text.
- Dashboard supports policy activation/scope/categories/retention/count,
  explicit creation, persistence, provenance/revision inspection, corrections,
  superseding and forgetting. Candidates can be activated/rejected, but candidate
  extraction itself is not implemented until M5.3.
- Validation: full local suite **878 passed, 3 skipped, 4 deselected** before
  the last added concurrency/conflict/anonymous tests; latest focused memory
  suite **8 passed**. Strict mypy passed 147 source files. Dashboard lint and
  TypeScript and Webpack production build passed after the final revision
  pagination UI adjustment, with the same pre-existing Voice effect warning.
- A SQL-backed voice bootstrap integration test passed using **test providers
  and transport**: synthetic audio -> test STT -> SQL recall -> model request ->
  test TTS -> output frame. This does not prove physical voice acceptance.
- Real browser + Groq: created a subject preference, refreshed, recalled its
  deterministic phrase in a fresh session; corrected it and got the new phrase
  in another fresh session; forgot it, inspected all revision content removed,
  then got an honest unknown answer in another fresh session. SQL traces show
  recall counts 1, 1, 0. Manifest ID joined to the model provider operation ID;
  the correction request selected the memory's revision 2. SQL confirmed all
  three forgotten revision contents were null.
- Local DB backed up again outside Git, then upgraded non-destructively to
  **0023_durable_memory**. `/v1/ready` confirms database connected.

## Remaining checkpoints

## Durable extraction foundation (0024)

- Uses the existing background job ledger, leases, retries, provider admission
  and worker shutdown. Successful exchange persistence enqueues a content-free
  job atomically with the completed turn receipt. Legacy extraction stays off.
- Source session/version/hash/user-message/sequence and server-derived scope
  are checked on both sides of the provider await. A scope generation changed
  by explicit creation, correction or forgetting fences delayed output.
- Bounded JSON proposals accept only verbatim first-person preferences/name
  statements with approved keys and matching committed source IDs. Sensitive
  and instruction-like transcripts are rejected; this conservative English
  extractor is intentionally limited, not a general factual inference engine.
  Inferred items default to candidates. Explicit changes and tombstones win.
- Session/project quotas and deadline/output bounds are policy pinned.
  Extraction does not await its provider during foreground conversation.
  Model requests use the shared context assembler and redacted manifests.
- Full local suite: **891 passed, 3 skipped, 4 provider tests deselected** before
  final extraction manifest/hash compatibility additions. Subsequent extraction
  tests: **10 passed**. Final focused extraction/context/version/memory
  compatibility suite: **31 passed**. Strict mypy: 148 files passed. Dashboard
  lint/type/build passed after final UI adjustments, with the existing Voice
  effect warning.
- Real browser/Groq `openai/gpt-oss-20b`: v4 published, committed preference
  conversation, background extraction accepted one candidate, UI showed source
  message and persisted activation. First job failed while the older worker
  was still loaded; refreshed worker completed the subsequent job. That earlier
  failed job remains visible and was not silently reset. Physical voice untested.
- Additive migration applied after backup and zero active leases; development
  database is at **0024_memory_extraction**. Existing four audit versions retain
  matching configuration hashes after default field expansion.
- Checkpoint commits: context `a6a323a`, explicit memory `79d5d71`; both pushed.

## Remaining implementation

## Execution controls (0025–0026)

- PostgreSQL aggregate reservations cover model calls, conservative input/output
  estimates, tool calls/results, deadlines, workflow steps and replan counts.
  Workflow turn links preserve the root budget/deadline across resumed turns.
  Concurrent reservations serialize; uncertain model dispatch keeps its reserve.
- Durable tool intents precede dispatch. Canonical argument hashes and stable
  workflow step keys prevent replay under a new model call ID. Ownership is
  rechecked at dispatch/settlement. Interrupted dispatched writes remain uncertain;
  synchronous handler cancellation cannot guarantee that its thread stopped.
- Trusted catalog capabilities describe source, risk, effects, idempotency,
  approval, timeout, output bounds and optional result schema. External actions
  require named method/action policies. Unsupported approvals are denied.
  Cost limits fail closed and cannot publish without validated pricing.
- Both application bootstraps wire execution controls only for opted-in versions;
  legacy direct behavior remains available. The dashboard edits version-pinned
  execution JSON, loads content-free budget/receipt inspection and obtains tool
  metadata from the backend catalog. Customer/weather handlers are labeled demo.
- Regression suite: **904 passed, 7 skipped** before final explicit error/cost
  publication checks. Subsequent runtime/tool/version/control tests:
  **493 passed**. Migration/backup/control checks: **9 passed**. Strict mypy:
  **138 files passed** with explicit API/runtime/worker/contracts/tools packages.
  Dashboard lint/type/production Webpack build passed; existing Voice effect
  lint warning remains. Scoped Ruff and diff whitespace checks passed.
- Real browser Groq `openai/gpt-oss-20b`: calculator answer **351**; execution
  `f98bf5e2-1be6-4932-8d3e-18d9d0702857` records **2 model calls, 1 completed
  tool, 169 tool-result bytes**. UI inspector displayed these persisted values.
  Saved/published v5 (`efaa0658-f025-49f3-a44d-783fb1b13792`) with one model call;
  session `74f02dd8-6520-4702-bdab-39a6dd4654fa` was refused before the second
  model dispatch. Fixed its initially generic API error; browser now shows
  **Aggregate model_calls budget exceeded**, with no fabricated assistant message.
- Backed up outside Git (SHA256
  `FD3851F24B18E0126CB490177A0A0AA60412CE3FF161593B66C2EC227F198A14`),
  confirmed zero active leases and applied additive migrations. Development DB
  is **0026_execution_links**; readiness passed. Physical M5 voice remains untested.

## Bounded durable plans (0027)

- Explicit `/plan` tasks use the pinned model to propose a validated public
  action graph, then execute through the existing WorkflowEngine. Ordinary
  messages retain the direct path. Schemas, bound tools, permissions, acyclic
  dependencies and retrieval-to-model dependencies are checked before dispatch.
- PostgreSQL stores plan revisions, committed step results and in-flight step
  intent. Cancellation blocks subsequent dispatch. Recovery is allowed only
  between steps, with no uncertain action and within the original deadline.
  Manual bounded replans preserve completed actions and the root counters.
- Project-scoped inspection, paginated revision history, cancellation, recovery
  and revision APIs enforce existing RBAC. Intelligence UI configures planning
  and inspects results, failures and uncertainty; viewers cannot mutate plans.
- Focused final runtime/tools/plans/controls/workflows/contracts/migration suite:
  **502 passed**. Strict mypy **144 source files passed**. Scoped Ruff passed.
  After adding recovery checkpoint hydration, workflow/plan regression tests:
  **14 passed**; strict mypy remained clean.
  Dashboard lint has zero errors and the existing Voice effect warning;
  TypeScript passed. Production Webpack build passed.
- Real browser/Groq `openai/gpt-oss-20b`, published v6
  `bcb2dbe9-dcde-4506-bc85-c495f8d26675`, session
  `df4e1d83-a993-4bb3-92f3-95b598bb63eb`: dependent calculator actions produced
  **351 then 702**. A separate RAG → model extraction → calculator plan
  `678fcfd1-b33f-4a04-a3dd-b68877c7736f` retrieved `ORCHID-FJORD-M4-739`,
  extracted **739**, and returned **1478**. Both answers survived refresh;
  the UI inspector showed the retrieved passage and all completed steps.
- Initial generated proposal failed validation. A subsequent proposal retrieved
  correctly but its model prompt read the original task rather than retrieval;
  calculator rejected the resulting prose. Fixed template instructions and
  deterministic validation of retrieval consumption; failed executions remain
  visible. No hidden reasoning or raw rejected proposals are retained.
- Integration tests prove real calculator execution, SQL RAG with a controlled
  model, conditional branching, one bounded replan, exhaustion, completed-action
  preservation, injected crash between steps, recovery, cancellation, project
  isolation and viewer restrictions. These tests do not prove physical voice.
- Backed up outside Git (SHA256
  `7929A093AFCAF739EE5D17788BB2D719AF9F11E10ABD19AF547EC0C8A0A6BE42`),
  checked zero active leases, applied additive migration **0027_durable_plans**;
  readiness passed. Natural voice planning and physical voice remain pending.
- Replanning is an explicit user-provided action graph, not an autonomous
  repair loop. Typed numeric template coercion and recursive orchestration are
  unsupported. Source/citation manifests for planned retrieval are M5.6 work.

## M5.6 — grounded knowledge and typed datasets

Implemented source/generation identities through retrieval, context selection,
model requests and answer validation. Sources resolve against published KB and
index-generation bindings, project/org scope, passage hashes and bounds. Required
citations fail before response persistence/playback if missing or fabricated.
Grounding inspection shows actual selected passages; source identity does not
prove that every generated claim is true. Allowlisted document/KB UUID filters
can only narrow the existing scope. Ordinary workflow and plan checkpoints retain
source references and revalidate them on recovery.

CSV/JSON ingestion reuses durable index jobs and publishes typed records with
chunks atomically. PostgreSQL is authoritative. Limits: 2 MB, 10,000 rows,
32 columns, scalar consistently typed records, 4,000 characters per cell.
JSON duplicate keys/nested objects/nonfinite values and malformed CSV are rejected;
formula-like strings remain inert. The typed interface supports lookup, projection,
filter, sort, count, sum, average, minimum, maximum and bounded grouping. It executes
no generated SQL/code. Results contain stable row IDs, pinned generation and a
contributing-row digest. Numeric aggregation uses binary floating point, not a
financial decimal guarantee. Results are capped at 32 KB. The approved query_dataset
tool derives project/version from the trusted session and obeys execution budgets.
Viewer reads use GET; mutation-method permissions remain unchanged.

- Live browser: ingested docs/sample-m5-orders.csv through the document text form;
  background indexing completed, SQL dataset rows = 3. The in-app file chooser
  timed out; browser multipart upload is not claimed. Multipart CSV upload and
  JSON ingestion were validated by integration tests.
- Published v7 8e91b4d2-608e-4043-8ea5-4b35aad7eda1, session
  695dba82-e68b-4cb6-97f1-372380a2807c. Dataset UI returned sum 128 and
  exact lookup M5-BETA amount 23 / row 2. Real Groq openai/gpt-oss-20b returned
  ORCHID-FJORD-M4-739 with the real chunk reference and a tool-backed total 128
  with the dataset passage reference. Both responses survived browser refresh;
  the Grounding inspector resolved the latter to all three original CSV rows.
- Fixed nested tool JSON-schema $defs placement after a real Groq rejection.
  The dataset turn made three model requests and two tool attempts: one invalid
  projection/aggregate combination failed safely, then the corrected query
  returned 128. The failed attempt remains persisted. Added an actionable safe
  invalid-query result without exposing submitted values.
- Added migration 0029 to persist grounding references in ordinary workflows;
  0028 adds datasets/manifests. Dev/test at 0029. Pre-0029 backup outside Git
  SHA256 37AC2CD7478948444A3D5A9AD183CA4D024D2C4E67E1487A07E9395378E2DC22.
  Zero active leases were checked before migration/restarts; readiness passed.
- Focused runtime/tools/datasets/grounding/plans/controls/workflows/versions/
  migration suite: 532 passed. Final dataset/grounding scoping and viewer checks:
  3 passed (SQL filters narrow scope, viewer GET succeeds and POST is forbidden).
  Strict mypy: 154 source files passed. Dashboard
  lint: zero errors, one existing Voice effect warning. TypeScript and production
  Webpack build passed. Seven existing published version hashes still match.
- Excel deferred: the repository has no configured XLSX parser/security dependency.
  Safe support needs ZIP expansion bounds, XML hardening, macro/external-link
  rejection and explicit formula/cache policy; it is not claimed by this slice.
- Query rewriting/reranking were not enabled without comparative measurements.
  Physical M5 voice and production load/latency acceptance remain pending.

## Remaining sequence

M5.7 validated model strategies, voice interruption and feedback; M5.8 scenario
evaluations and complete dashboard integration; M5.9 migration/security/load/
provider/browser/physical voice acceptance remain pending.
Model strategy currently defines configuration only (extraction selection is
already wired). Summary/primary/fallback strategies require their M5.7 checkpoint
before acceptance. No M5 physical microphone-to-speaker loop is claimed.

## M5.7 — in progress, primary selection foundation

Wired IntelligencePolicy.models.primary into text and voice runtime startup;
legacy/default versions retain their base binding. Context assembly manifests now
record actual request provider/model, including extraction assembly. Publication
checks account availability for selected Groq response/extraction models and checks
production provider authorization for those bindings. Unsupported separate summary,
fallback and explicit capability strategies are refused with actionable conflict
codes until their execution/verification paths exist; these are pending M5.7 work,
not implemented features. Summary-request correlation itself is still pending.

Tests: 311 passed (runtime unit, model strategy, execution controls, versions).
Strict mypy 154 source files passed; scoped Ruff and diff checks passed.
The model-strategy tests use a controlled provider and prove pinned primary selection,
actual request metadata, voice bootstrap selection and publication refusal; they
are not live provider/physical microphone evidence. No frontend changes or new
migration in this slice. No M5.7 browser/live model strategy acceptance yet.
API/background processes are still loaded from the M5.6 startup; restart safely
once the next integrated strategy slice is ready (after checking leases).

Next: wire separate summary provider/config with correlated request manifests,
implement bounded conservative fallback with per-attempt budgets and no replay after
partial output/tool effects/uncertainty; validate capabilities/account availability,
expose strategy editor/evidence; feedback persistence/UI; voice intelligence and
physical acceptance. Then M5.8 scenarios and M5.9 final gates.


## M5.7 strategy and feedback checkpoint (2026-10-08)

Wired separate summary models in text/voice with actual request manifests and
correlated operations. Extraction retains its existing job path. Added a small
typed capability allowlist and account access validation for explicit selections.
Strict structured output remains explicitly unsupported by the streaming adapters.
Access metadata does not guarantee billing/quota for an actual chat request.

One configured fallback is admitted only after an auth/invalid-request/rate-limit
rejection of the first request, before any stream output, plan step, prior model
reservation or tool receipt. Timeouts/unknown errors, partial output, cancellation,
uncertain actions and stale owners cannot trigger it. Failed debits are retained;
new attempt uses the same aggregate budget/deadline. Actual provider/model,
parent request and reason are persisted in forked context/grounding manifests.

Added 0030_response_feedback: authenticated actor ratings of committed assistant
responses, durable project/session/turn/version linkage, viewer restrictions and
safe 404 scoping. Feedback never mutates policy or immutable versions. Added
strategy editor and feedback inspector. Speech omits machine citation UUID labels;
normalized stored text retains citations.

Live testing found and fixed the legacy summary trigger/conservative M5 assembly
mismatch. Summary triggering now uses assembly evidence, bounded complete-message
batches (at most four, shared budget) and durable prefix coverage. A source that
cannot fit fails explicitly; context_budget_exceeded has an actionable API error.
Original uncertainty/replay protections remain intact.

Live browser project 42c3ef6c-2781-4c68-8c20-44f8340125b6, agent
2f8e4466-58a5-482a-badc-2c302e7eceda, published v2
98fcd11c-3b58-4c5b-be93-5420fe0acb96, session
1eca3e03-3dab-42f1-9f14-e90ae43ea775. Groq primary openai/gpt-oss-20b and
summary openai/gpt-oss-120b returned AMBER-M57 from older history. Both models
appear in request manifests; the turn consumed two model calls. Helpful/correctness
feedback for response 00d45c95-45f7-4008-81fa-76aa5e295a83 survived reload,
linked to turn 0eda142c-2a1c-4d35-bd0b-023da0e631fb. The original small-limit
session preserves the pre-fix incorrect answer and failed receipt as audit evidence.
Fallback forced-rejection checks are controlled integration evidence, not live
provider-error evidence. No physical M5 microphone-to-speaker proof yet.

Validation: 422 focused runtime/worker/context/strategy/feedback/control/plan/
grounding/migration/backup tests passed. Final context-error mapping/scoping checks
passed: 15 tests with zero failures. Strict mypy passed 159 source files. Scoped Ruff
and diff checks passed. Dashboard TypeScript and production Webpack build passed;
ESLint zero errors, one existing voice effect warning. Dev/test head 0030.
Pre-0030 backup outside Git SHA256:
65F0297312E82157B27420011F87B93FBB04C176DE1091927DEF50A2628F8DF6.
Zero leases checked before migration/restarts. Latest context-error mapping needs
next safe process reload. Corrected the existing non-UTF8 dash in this progress file.

Continue M5.8 multi-turn scenarios, deterministic constraints, resumable scenario
steps and inspection; then M5.9 full regression/live/physical voice gates. Reuse
these browser fixtures. Overall M5 remains partial until final acceptance.


## M5.8 evaluation and inspection checkpoint (2026-10-08)

Added a scenario grader to the existing evaluation API, job ledger and result
store. Definitions use existing case.expected JSON; results retain expected
constraints, per-step outcomes, session/trace/turn/execution/request IDs and safe
context/grounding/budget/tool/plan metadata. No new migration or parallel queue.
At most eight steps: message, remember, correct and forget. Memory targets are
limited to seeds created in that isolated evaluation session, with durable
revisions and atomic mutation/checkpoint commits. Job ownership is checked before
mutations and provider dispatch. A takeover reuses each message request key;
committed responses are loaded and uncertain actions cannot be replayed.

Deterministic checks cover actual provider/model selection, bounded assembly,
selected/excluded source IDs/kinds, retrieved document/chunk IDs, valid citation
IDs, tool receipt states, aggregate budget ceilings, plan state and uncertainty.
Answer graders remain exact/normalized/facts/JSON/tool/policy. Citation identity
checks establish provenance, not factual entailment of every generated claim.
query_dataset is admitted as an existing bounded read-only evaluation tool.
External side-effect tools remain prohibited. Scenario input_text is a display
label; production runtime messages come from the validated steps.

The dashboard creates and queues scenarios against exact published versions;
results show each step, expandable checks/evidence and persisted session/trace
links. Existing memory, context, planning, receipt, strategy and feedback
inspectors remain in use. Viewer mutations are forbidden and foreign resources
retain safe 404 behavior.

Live browser run d534f821-f810-474f-a536-3e374cf78b7f, session
f1e31315-3389-425c-a533-568eec63e4c2, trace
7adf34d49fd24e83a276d91d503cc6ab, on published version
98fcd11c-3b58-4c5b-be93-5420fe0acb96 completed with one passed scenario,
zero failed and zero errors. All six steps passed: amber recall, explicit teal
correction, teal recall, forgetting and exclusion of memory. Actual Groq model
openai/gpt-oss-20b appears in all three bounded completed request manifests.
Browser reload preserved results; step-evidence expansion worked. SQL confirmed
memory bfe8129a-d881-4c8c-9592-305997cf1f25 forgotten at revision 3 with null
content. Forgetting does not erase earlier conversation messages; the final
reply still said Teal from history, while no memory source was assembled.

Automatic evidence: 704 focused M5/runtime/contracts/worker/tools/evaluation/
migration/backup tests passed. Complete repository suite: 962 passed, 7 skipped,
zero failed (191.65 seconds); skips are opt-in external-provider checks.
Seven new production-entry scenario tests cover memory provenance and RBAC,
model/tool budgets with expected failure, committed-turn takeover, foreign/policy
schema rejection, durable two-step planning, indexed document/chunk citations,
and configured fallback. Existing M5 suites supply adversarial isolation,
untrusted evidence, stale extraction/tombstones, cancellation, uncertainty,
result limits, timeouts, required knowledge, datasets, model capability rejection
and execution fencing. Those controlled providers establish deterministic safety;
they do not prove physical voice or live provider error recovery.

Strict Linux mypy passed 160 source files; scoped Ruff and diff checks passed.
Dashboard TypeScript passed; ESLint zero errors with one existing voice effect
warning. Production Webpack build passed in a temporary copy outside OneDrive
using the same installed dependencies and source. The in-repository attempt
failed with Windows EPERM unlink under .next while development was running.
No .env or runtime configuration changed. Dev/test migration head remains 0030.
The scenario runner is a text production entry point. Voice semantics have
runtime/worker regression coverage; physical M5 voice acceptance is still pending.

Continue M5.9 integrated/live and opt-in provider voice checks. API/background
already load the scenario implementation, but the final extra initial ownership
check needs the next safe reload. Voice supervisor was started after verifying
zero active leases; no physical M5 microphone turn has yet been demonstrated.


## M5.9 integrated acceptance checkpoint (2026-10-08)

See m5-acceptance.md for complete evidence, failed attempts, source identifiers,
validation and remaining gates. Overall M5 remains PARTIAL, not deployment-certified.

Fixed current-memory precedence without promoting recalled text to instructions;
empty/whitespace final provider responses now fail before assistant success/TTS;
internal planner/workflow JSON bypasses Markdown normalization; generated plan LLM
steps receive their original task and current action input. Planner JSON protocol
now has a fixed internal system instruction, counted by the existing assembler.
No pinned model, configuration hash, workflow contract or safe-replay boundary changed.
LiveKit now reports participants already present at connection so an occupied room
cannot be closed by the empty-room idle timer. Added regressions for every fix.

Latest full repository/M4 regression: 968 passed, 7 skipped, 0 failed, 17 existing
warnings, 191.16 seconds. Final focused runtime/planning/scenario checks: 316 passed.
Strict Linux mypy passed 165 source files including realtime after the final change.
Scoped Ruff and diff checks passed. Separate opt-in provider run: 3 passed,
11 real audio turns across two LiveKit connection cycles, 22 persisted messages,
real AssemblyAI/Groq/ElevenLabs, RAG, corrected memory, calculator and lease cleanup.
It used generated input speech and received output PCM, not physical mic/speaker.
Dashboard TypeScript/lint/build results from M5.8 remain applicable: no frontend,
package or lockfile changes in M5.9. OneDrive build workaround remains documented.

Live browser: v4 session e9025ddd-e2bd-41ea-84e8-ea851f3a854d first returned dataset
128 and safely rejected invalid proposals, then after the fixes completed plan
3e8a4075-ab10-4412-8d77-2e1ecef485ec with tool results 351/702 and final LLM
answer 702. Refresh preserved both conversations. Plan-only session ee417185
also completed; its inspection showed durable steps, budgets and no-effect receipts.
Helpful/correctness feedback was saved on its committed response.

Strict citation v5 session 2118b74f-5a21-4fc3-b47b-e45e9957fb77 returned
ORCHID-FJORD-M59-739 with the exact canonical citation. SQL verified retrieved
chunk/document/generation, selected context, actual model and recorded citation.
Live Tools and Plans evaluation f3e1b47f-86f0-4236-a1ef-f6e4111267ba: two cases
passed, zero failed/errors (calculator/dataset and bounded planning).
Live Grounding evaluation 4d6192c8-71a5-42c0-af30-7c984dae5e8a: one failed case,
zero errors; source/citation/model/bounds passed but identifier hyphens differed.
Unchanged retry dea1dac2-7af3-44de-a92a-d1c34f615425 also failed: runtime rejected
an answer without a valid citation as knowledge_unavailable; no assistant commit,
uncertain receipt preserved, no automatic replay. These remain failures; graders
and required grounding were not weakened.

API readiness verifies DB connected on Docker 5433; dev revision remains
0030_response_feedback. API/background/voice safely restarted after zero active
leases/jobs/turns were checked. An older duplicate October 7 voice supervisor was
identified and safely stopped; one final supervisor process chain remains.
No .env/secrets changed, no development DB reset, no new migration.

Remaining: physical M5 microphone/speaker and Hindi audio/interruption acceptance;
consistent exact identifier/citation output from the actual selected model;
live budget/security failure drills beyond deterministic integration coverage;
production deployment/load/monitoring/backup/provider-quota gates. Mixed-history
final planning response is now live verified, while broader provider proposal
reliability still requires measurement. External approval/cost/strict structured
output capabilities remain explicitly unavailable, never silently simulated.

### 2026-10-09 — historical final-hardening attempt (Docker blocked)

Continued from 801c420 without restarting M5. Required grounding now validates
model-proposed exact source excerpts and complete value tokens against verified
pinned SQL passages, deterministically renders canonical citations, and records
content-free quote spans. This closes the citation-only validation gap that let
Unicode-mutated identifiers pass. The historical missing-citation rejection
remains preserved; raw rejected output was not recorded, so its exact format is
unknown. Missing/malformed citations are reproduced deterministically.

One repair call uses the same model/turn/budget/deadline. It cannot rerun tools,
retrieval or planning, and unexpected repair tool calls fail closed. Required
empty knowledge fails before model dispatch. Required JSON tokens are not exposed
as answer events. Agent identity was added to the grounding session scope check;
its database regression is pending. Required grounding is now explicitly extractive:
unsupported paraphrases/derived values are rejected, not approximately matched.

Verified: 816 unit tests passed, zero failed; 21 new runtime cases. Strict Windows
mypy contracts/runtime/API: 141 files passed. Scoped Ruff, diff and credential
pattern checks passed. Collection: 1008 tests; 12 new API/SQL cases collected,
not executed. Conflicting environment model overrides were added to the existing
pinning integration test, which also awaits execution. No frontend/schema/env or
dependency changes; no new migrations, commits or pushes.

Docker Desktop's stale sailor-ingest.sock prevents engine startup. Stop/start
failed; automatic approval review blocked exact socket removal, and user manual
recovery is pending. Do not bypass that rejection or reset Docker/database data.
Next: restore engine, reuse Compose PostgreSQL, execute focused SQL grounding and
model regressions, broader M5/runtime/RAG tests, full suite and strict Linux mypy;
then run a few safe live Groq checks on existing fixtures, update evidence, inspect
diff/secrets, commit and push validated changes. Do not repeat paid voice tests.
Grounding/overall M5 remain PARTIAL. Physical voice is NOT VERIFIED and outside
this run; deployment-only production gates remain open.

### 2026-10-09 — Docker validation retry

Nine intended changes preserved from 801c420; no implementation restart or unrelated
edits. Docker 29.8.0 healthy; existing xymphony-postgres 5433 reused. Dev/test head
0030_response_feedback, single migration head, dev vector 0.8.6. Prior M5 records
and original failed evaluations remain. No environment file/schema/storage reset.

Windows's SciPy _ni_label DLL was blocked by Application Control, causing 12
indexing setup errors. Linux real pinned embeddings initialized to 384 dimensions;
validation used the existing Python image with read-only source. Initial Linux
failures were new-test contract assumptions, corrected to attachment 201,
persisted message parts, and budget rejection 409/execution_control_rejected.
Exact 12 pending API/SQL nodes: 12 passed, zero failures/skips (39.03s).
M5 integrations/runtime/tools/RAG/retrieval: 587 passed (133.97s).
Linux strict mypy: 165 files passed. Scoped Ruff passed; broader Ruff has six
pre-existing I001 findings in unchanged files, documented in m5-acceptance.md.

First full Linux suite: 1000 passed, 7 skipped, one environment failure because
backup/restore requires Docker CLI. Provisioned CLI/socket access in a separate
compute container, without changing DB containers/storage; backup/restore passed
one test (44.69s). Final full suite: **1001 passed, 7 skipped, zero failed/collection
errors**, 248.62s, 17 existing warnings. Seven existing opt-in skips unchanged;
33 additional passing cases are 21 runtime plus 12 API/SQL regressions.

Live HTTP API/worker used real Groq openai/gpt-oss-20b and existing M5 fixtures:
grounding runs 7788d1d9-6bd5-4730-91ce-32240c4adcc3 and
cef004aa-a349-4ea9-ad9d-93e60ba5975f each passed the unchanged scenario with exact
ASCII ORCHID-FJORD-M59-739 and resolvable quote/citation, one model call each.
Persisted answer hashes/spans/model manifests, reload, feedback and foreign-project
404 behavior verified. No paid repair/failure injection or physical audio run.

Tools/plans run e76f4c48-d7ea-4cfd-8046-b3db711b4236: one case passed, one failed.
Calculator 351 and actual dataset sum 128 passed. Live plan was rejected with
execution_control_rejected before any plan/tool/assistant commit; uncertain receipt
retained. Exact rejected proposal reason not recorded; do not infer its schema field.
No quota-consuming retry or automatic replay. Broader live planning reliability
remains open. Evaluation capacity correctly rejected a third simultaneous run;
it was queued only after earlier jobs completed, without policy changes.

Grounding PASS for tested strict extractive contract; not a universal semantic
truth/provider-availability guarantee. Overall M5 PARTIAL: physical voice remains
NOT VERIFIED, live planning reliability/Windows dependency policy/production gates
remain. See acceptance doc for exact nodes, IDs, failures and final validation.
Validation services drained after zero active development jobs/turns; both compute
containers stopped without deletion. Existing Compose PostgreSQL remains healthy.
The nine scoped files form the validated grounding checkpoint; final Git hash and
push/synchronization are reported separately after the normal commit/push.
