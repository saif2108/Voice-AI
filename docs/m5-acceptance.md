# M5.9 integrated acceptance — 2026-10-08

## Status

**M5 is PARTIAL.** The implementation checkpoints and automated regressions
are validated; physical M5 microphone/speaker acceptance and several live-model
reliability gates remain open. A successful controlled test is not a live-provider
or physical acceptance claim.

M5.7 is checkpoint d07ed35 (model strategy, controlled summary, safe fallback,
capabilities, feedback). M5.8 is checkpoint 83f8700 (durable scenarios and
inspection). This checkpoint contains the integrated acceptance fixes below.

## Defects fixed

| Defect | Established cause | Fix and evidence |
|---|---|---|
| Voice recalled amber after an explicit teal correction | Current memory revision was assembled, but older assistant history could win | Fixed, budgeted runtime guidance makes current memory evidence take precedence over older assistant claims; recalled contents stay in untrusted user evidence. Real repeated voice test subsequently answered teal. |
| Empty provider output was accepted as an assistant answer | The no-tool final stream path admitted empty/whitespace text as success | Fail with a normalized provider error before response admission, persistence or TTS. Regression checks exact error classification and a subsequent successful turn. No synthesized answer or automatic retry. |
| Structured planner JSON could be corrupted | Markdown presentation normalization unescaped quoted JSON strings before parsing | Preserve internal planner/workflow text until parsing; normalize final presentation only. Quoted/backslash plan regression passes. |
| Generated-plan answer confused previous dataset total with current calculator result | The plan LLM action received its resolved input but omitted the original task | Include original task and current action input as explicitly labeled data for generated plans. Existing pinned workflow semantics stay unchanged. Regression verifies both inputs; a live mixed-history plan subsequently completed with 351, 702 and final LLM answer 702. |
| Planner output protocol competed with conversational task wording | JSON requirements shared the user task message while the system asked for natural-language answers | A fixed internal operation instruction requires plan JSON, retains published instructions and is counted in context. Invalid proposals still fail closed; no automatic retry or action replay. A mixed-history tool/tool/LLM plan passed afterward. |
| Occupied LiveKit room could be treated as idle | SDK initializes already-present participants without participant_connected events | Emit initial participant lifecycle notifications after connect. Unit regression and two real audio connection cycles verify the path. No lease, PCM, admission or backpressure relaxation. |

The paid audio harness now waits for runtime completion and returned audio before
the next utterance. Cleanup checks an expired lease, stopped worker and rejected
ownership; retained worker_id is an existing fencing/history contract, not a bug.
These harness changes call the real runtime and providers; they do not substitute
STT/LLM/TTS responses.

## Live browser evidence

Disposable project: 42c3ef6c-2781-4c68-8c20-44f8340125b6.
Agent: 2f8e4466-58a5-482a-badc-2c302e7eceda.
All versions and failed attempts are retained as audit evidence.

- v3 session 050358ba-53ba-4f7d-a045-0ebbe009e524: real Groq greeting,
  document-dependent identifier, calculate result 351, and query_dataset total
  128 with generation and row provenance. An invalid dataset call was rejected
  safely, then the model corrected its arguments. Its first completed plan had
  correct tool results but an incorrect final answer; this is not a pass.
- v4 f27ebecd-ca38-4e79-be8b-06b76f6a8878 raises the published output limit to
  4096; no old version or .env was changed. Session
  e9025ddd-e2bd-41ea-84e8-ea851f3a854d returned dataset total 128, then rejected
  two invalid plan proposals without dispatching plan actions. Separate diagnostic
  Groq calls produced valid JSON, so the exact live proposal defect was not
  established from raw output. Do not assert that formatting or token exhaustion
  was its proven cause.
- After the internal planner instruction and original-task fixes, the same mixed-history
  session completed plan 3e8a4075-ab10-4412-8d77-2e1ecef485ec. Durable outputs
  are calc1=351, calc2=702 and answer="702"; the graph includes an actual final
  LLM node. Its Groq request and both tool operations succeeded. This verifies the
  corrected final answer despite earlier dataset total 128. A single successful
  run does not guarantee that all model proposals will satisfy the schema.
- v4 plan-only session ee417185-6dab-4ba9-9caf-11fdd57b8428 returned **702**.
  Plan/execution b4f7dc57-ed33-4fd6-a358-4308abb0bd3a is completed, with two
  durable calculate actions returning 351 and 702. Inspection showed two completed
  no-effect receipts, two plan steps, one model call and bounded context. Completed
  plans correctly disable cancellation/recovery controls.
- Helpful/correctness feedback persisted for response
  bdcc7cdb-2d4d-4d35-835f-98f85fa41c3d, linked to that execution and the
  authenticated actor. Earlier M5.7 feedback reload persistence remains verified.
- v5 86942eba-7f4d-44a2-b4e7-8569ee167023 explicitly requires citations.
  Session 2118b74f-5a21-4fc3-b47b-e45e9957fb77 returned
  ORCHID-FJORD-M59-739 [source:12ccfefe-efda-47bf-a575-05feeb3e4f5b].
  Request fb1b119a-6215-4fac-b891-ab34f3622aee records Groq
  openai/gpt-oss-20b, input estimate 4440/8192, reserve 4096, retrieved chunk,
  document 27a7de74-f4d9-4614-a4bb-330a66c1b236 and immutable generation.
  Grounding manifest contains the same valid citation; rag.retrieve and llm.call
  operations completed successfully. Retrieval reached the real answer path.
- M5.9 Live Grounding evaluation run 4d6192c8-71a5-42c0-af30-7c984dae5e8a
  completed with **0 passed, 1 failed, 0 errors**. Its source/document/citation,
  model/provider, bounded-context and receipt checks all passed. Its exact-fact
  check failed because Groq changed ASCII hyphens in the identifier to Unicode
  hyphens. Session 26191927-9484-4fbf-99e1-0122bcefd84b and trace
  063e58d1148346c1960c7228ccc40357 preserve the result. The grader was not weakened.
- Unchanged grounding retry dea1dac2-7af3-44de-a92a-d1c34f615425 also
  completed **0 passed, 1 failed, 0 errors**. Runtime rejected the answer with
  knowledge_unavailable because no valid citation was recorded. Its request still
  selected the indexed sources and pinned Groq model. No assistant response was
  committed; receipt is uncertain and was not replayed. Session
  c96030fd-ced2-4a7a-b2b7-8d606dfa2ae2, trace
  536080b8dfa24fca97ec6e1f5f128f09. This is a remaining live-model grounding
  reliability gate; neither failure was hidden or graded as a pass.
- M5.9 Live Tools and Plans run f3e1b47f-86f0-4236-a1ef-f6e4111267ba
  completed **2 passed, 0 failed, 0 errors**. The calculator/dataset scenario
  checked actual completed receipts, model pinning, context bounds and budgets;
  session d8c10d73-1c8c-4537-b929-1de87cbbe33b returned 351 then 128. The
  planning scenario completed real two-step calculation and returned 702 in
  session 84b854bd-7c2e-4020-88d9-9c36fddd9c6d.
- M5.8 memory scenario run d534f821-f810-474f-a536-3e374cf78b7f remains
  completed with one passed scenario, six successful steps and durable revisions
  1/2/3. Forgetting excludes recalled memory but does not erase conversation history.

Structured dataset document: 26c6a0ae-b82e-4beb-b1e9-d0ab3c18c7dc,
generation 2aeffd9b-691f-4be8-81ad-ebc13c251ca0, rows 1/2/3, total 128.
The live documents were ingested through Add and index text. This M5.9 browser
run does not claim multipart file-picker upload acceptance.

## Real provider/audio evidence

The opt-in tests passed **3 tests**, including real Groq English/Hindi text
language checks and an English LiveKit -> AssemblyAI -> Groq -> RAG/tools ->
ElevenLabs -> received PCM path. The audio test completed **11 turns across two
connection cycles**, persisted 22 messages, recalled/corrected memory, retrieved
facts repeatedly, invoked calculate for 351, recorded pinned Groq model/context
manifests and proved released worker ownership. Runtime completion and returned
audio were checked before advancing. No transport/STT/LLM/TTS mocks were used.

Input was generated speech published as real PCM, not a physical microphone.
Receiving PCM does not prove that a human heard speakers. Hindi microphone/STT/
TTS, physical interruption, browser permission denial and physical speaker quality
are **NOT VERIFIED for M5**. Earlier milestone manual reports are not new M5 proof.
Controlled cancellation, timeout, uncertainty and takeover regressions are separate
from physical/provider fault acceptance.

Intermediate paid attempts exposed the memory-precedence, empty-answer and
initial-participant defects above. Another attempt completed all first-cycle
turns but failed an incorrect harness expectation that worker_id must be null.
The final opt-in result was 3 passed, 0 failed (181.67 seconds); failed attempts
are not hidden or counted as successful runs.

## Validation

- Complete repository regression, including existing M4 tests: last completed
  run **968 passed, 7 skipped, 0 failed**, 191.16 seconds. Skips are opt-in tests.
- Separate opt-in real provider tests: **3 passed, 0 failed**, 181.67 seconds.
- Strict Linux mypy: **165 source files passed**, including realtime.
- Latest focused runtime/planning/scenario suite: 316 passed (48.23 seconds).
- Scoped Ruff: passed. git diff --check: passed.
- Dashboard M5.8 TypeScript: passed. ESLint: zero errors, one existing voice effect
  warning. Production Webpack build passed outside OneDrive using the same source
  and installed dependencies. In-repository build hit EPERM under .next while dev
  was running. M5.9 makes no dashboard/package/lockfile changes.
- API health and readiness: passed; readiness verified database connectivity.
  Development Alembic revision remains 0030_response_feedback. No new migration.
- Final continuation rerun: 968 passed, 7 skipped, 0 failed (191.16 seconds).

## Environment and remaining gates

API 8000, dashboard 3000, Docker pgvector 5433. Native PostgreSQL 5432 untouched.
Final API/background/voice processes were safely reloaded during acceptance.
A duplicate October 7 voice supervisor was discovered on continuation and stopped
only after verifying zero active voice leases and matching its exact repository
command. One current supervisor process chain remains. No provider configuration,
credentials or .env changed; no development database reset.

Before declaring M5 COMPLETE:

1. Demonstrate physical M5 browser microphone/speaker turns, including knowledge,
   tools, listening recovery, interruption and configured Hindi audio.
2. Measure live model plan-proposal reliability beyond the successful integrated
   case. The generated-plan LLM answer in mixed history is now verified after the
   original-task and internal-protocol fixes.
   Invalid proposals must continue to fail closed, without hidden substitution,
   automatic replay or fabricated actions.
3. Re-run strict identifier/citation acceptance with exact identifier characters.
   The recorded model formatting failure remains a failure, not a grader bug.
4. Run remaining live evaluation scenarios for tool/planning/budget/security as
   needed. Deterministic integration coverage is verified; memory, grounding,
   tools and planning scenarios have been exercised in the live dashboard run.
   The exact-identifier grounding scenario retains a recorded failed attempt.
5. Complete deployment-specific production gates in deployment/architecture docs:
   credentials and quotas, TLS/CORS/auth configuration, monitoring, capacity/load,
   backup/restore and operational worker/provider failure drills in the target
   environment. Local tests do not certify production deployment.

Approved external actions requiring an approval service and cost ceilings without
validated pricing remain intentionally rejected. Strict structured-output model
capability remains unsupported by the streaming adapters; it is not silently
advertised. No new architecture or permissive security bypass was introduced.

## 2026-10-09 final hardening — historical Docker-blocked attempt

Starting HEAD: `801c420c6dab186725ae924b516ef838388931a8`. The results above
are historical checkpoint evidence, not results of this continuation.

### Diagnosis and implementation

- Failure A: the original validator checked citation syntax and source identity,
  but did not compare the generated assertion with source content. A valid
  citation could therefore accompany Unicode-mutated identifier characters.
- Failure B: required citation validation rejected the generated answer. The
  rejected raw answer was not retained in the recorded evidence; its exact
  missing/malformed citation shape cannot be established from that record.
  Deterministic runtime tests reproduce both absent and malformed citations.
- For the existing `citations_required` policy, models now propose bounded JSON
  excerpts with source IDs. The repository verifies exact substrings and complete
  value tokens against SQL-verified, pinned passages. Canonical citations and
  content-free source/answer span metadata are rendered deterministically.
  Legacy excerpt-plus-citation responses must satisfy the same exact check.
  No identifier normalization or evaluator relaxation was added.
- A rejected output can trigger one regeneration through the original runtime,
  model controller, turn identity, budgets and deadline. It cannot rerun retrieval,
  plans or tools. Unexpected repair tool calls are explicitly rejected. Internal
  JSON tokens are withheld from response events until validation succeeds.
- Missing required passages fail before the provider request. Direct and repair
  validation resolve sources selected for the actual model request. Grounding
  repository scope now also checks the session's agent ID.
- This is **extractive grounding**, not a general semantic truth or relevance
  proof. Required answers must be verbatim source excerpts; unsupported paraphrases
  and derived calculations fail closed. Tool/plan configurations without required
  citations retain their existing answer behavior. Streaming JSON proposals do not
  enable the separately unsupported strict structured-output provider capability.

### AUTOMATICALLY VERIFIED in this continuation

- Full unit suite: **816 passed, 0 failed** (18.03 seconds); one existing
  Starlette/AnyIO deprecation warning. Twenty-one new production-runtime unit cases
  cover exact identifiers, numbers, versions, timestamps, names/backslashes;
  mutation and token-prefix rejection; citation repair/rejection; correct chunk
  selection; empty retrieval; bounded regeneration; request/turn identity and
  content-free traces; budget/deadline rejection; cancellation; and no tool replay.
- Strict Windows mypy over contracts/runtime/API: **141 source files, no issues**.
  This does not substitute for the required strict Linux 165-file check.
- Scoped Ruff, diff whitespace check and credential-pattern scan: passed.
- Full collection: **1008 tests collected**. Twelve new API/SQL cases are collected
  but **NOT RUN**: exact answer persistence and span resolution, recorded failure
  repair shapes, unsupported/numeric/wrong-source rejection, aggregate model budget,
  and organization/project/agent/version scope mutation.
- The existing primary-model integration test now injects conflicting environment
  model names; its execution remains pending with the other integration tests.
- No schema/migration, frontend, dependency, lockfile or environment-file changes.
  Dashboard TypeScript/build/ESLint were not rerun because frontend is unaffected.

### LIVE/BROWSER VERIFIED in this continuation

**NOT VERIFIED.** Docker Desktop fails before its engine starts: its Ingest server
cannot rename the stale `sailor-ingest.sock` endpoint. Normal stop/start did not
restore it. Automatic approval review blocked removal of that exact transient
socket, and manual engine recovery was requested. No workaround deletion, factory
reset, database recreation, or native PostgreSQL modification was performed.

Database-backed focused/M5/full regression, strict Linux mypy and live Groq RAG,
text/tools/dataset/planning/feedback/manifest/evaluation checks remain pending.
The historical 968-pass/7-skip baseline has not been rerun against these changes.
Changes remain uncommitted and unpushed until required validation completes.
Grounding acceptance remains **PARTIAL**, not PASS based on unit tests alone.

### MANUAL/PHYSICAL VOICE and PRODUCTION-ONLY GATES

**PHYSICAL VOICE ACCEPTANCE = NOT VERIFIED IN THIS RUN**, explicitly outside
scope. Production deployment gates above remain open. Overall M5 is PARTIAL.

## 2026-10-09 Docker retry — final software validation

This section supersedes the blocked status above; the original failures and
earlier test attempts are retained. No M5 implementation restart occurred.

### Environment and fixture diagnosis

- Docker Desktop 29.8.0 was available after the user's recovery. Existing Compose
  container `xymphony-postgres` was healthy on host 5433. Native PostgreSQL 5432
  was untouched. No socket removal, pruning, persistent storage recreation or
  database reset occurred.
- Development and isolated test DBs were already at `0030_response_feedback`,
  the sole migration head; development pgvector is 0.8.6. Prior M5 project,
  documents/generations and failed evaluations were present and preserved.
  Existing migration/backup tests create and remove only their checked disposable
  test databases; normal integration fixture cleanup is confined to `xymphony_test`.
- Initial Windows run: 12 setup errors because Application Control blocked SciPy's
  `_ni_label` DLL, preventing real embedding initialization. No fake embedding or
  application fallback was introduced. Linux embedding initialization produced
  the expected 384 dimensions using the pinned real model.
- Linux first run: 12 failures due to a new fixture's incorrect attachment status
  assumption. Next run: 7 passed/5 failed, exposing two additional assertion
  mistakes. Fixed only the test: attachment **201**, message text from
  `parts[0].payload.text`, aggregate budget rejection **409** with
  `execution_control_rejected`. Existing API contracts/validators were unchanged.
- Linux validation used the existing `xymphony-python-build:m4` image with source
  mounted read-only, disposable validation tools installed inside compute
  containers, and the existing Docker DB. Live HTTP API/background processes ran
  in the Linux validation container; no dashboard/browser or physical voice run
  is claimed. Windows embedding startup still requires local policy/environment
  repair; Linux results do not certify that Windows dependency environment.

### AUTOMATICALLY VERIFIED

- Exact pending module: `tests/integration/test_m5_grounding_hardening.py`:
  **12 passed, 0 failed, 0 skipped**, 39.03 seconds. Node IDs:

```text
test_exact_answers_repair_and_survive_reload[exact]
test_exact_answers_repair_and_survive_reload[hyphen]
test_exact_answers_repair_and_survive_reload[missing]
test_exact_answers_repair_and_survive_reload[invalid]
test_invalid_claim_never_persists_after_one_repair[unsupported]
test_invalid_claim_never_persists_after_one_repair[numeric]
test_invalid_claim_never_persists_after_one_repair[wrong_source]
test_regeneration_shares_execution_model_budget
test_grounding_restore_rejects_context_scope_mutation[project_id]
test_grounding_restore_rejects_context_scope_mutation[organization_id]
test_grounding_restore_rejects_context_scope_mutation[agent_id]
test_grounding_restore_rejects_context_scope_mutation[agent_version_id]
```

Each node's full ID is the module path above, `::`, then the listed node name.
These API/SQL cases cover excerpts, canonical citations, source spans/hashes,
persisted answers, bounded repair, turn/model identity, aggregate model-call budget
and scope mutation. Deadline/cancellation/no-tool-replay are covered by the existing
21 new runtime cases and broader execution/planning tests, not claimed as extra
behaviors of these 12 nodes.

- Focused M5 integration modules plus runtime/tools and discovered RAG/retrieval
  suites: **587 passed, 0 failed**, 133.97 seconds. Includes environment-vs-published
  model pinning, summary/fallback policy, execution controls, memory/extraction,
  context redaction/budgets, plans, datasets, feedback and isolation.
  Two initial command selections referenced nonexistent test paths and exited
  before execution; corrected to the actual discovered paths without test changes.
- Initial complete Linux run: **1000 passed, 7 skipped, 1 failed**, 253.00 seconds.
  The sole failure was missing Docker CLI for the existing backup/restore test.
  Provisioned a separate compute validation container with CLI/daemon socket
  access, without changing Compose or DB storage; backup/restore then passed
  **1 test**, 44.69 seconds. No skip or mock replaced that test.
- Final complete Linux suite: **1001 passed, 7 skipped, 0 failed, 0 collection
  errors**, 248.62 seconds, 17 existing warnings. All seven skips remain opt-in
  external-provider tests; none were added or changed. The increase from 968
  passing baseline tests is exactly **21 runtime + 12 API/SQL new cases**.
- Strict Linux mypy: **165 source files passed**. Prior Windows 141-file result
  remains historical; no Linux result was inferred from Windows.
- Scoped Ruff: PASS. Whole-repository Ruff: **six pre-existing I001 findings** in
  unchanged migration files 0005/0006/0007/0008 and unit tests
  `test_runtime_media_bridge_voice_output.py` / `test_handlers.py`. Their diff is
  empty; no unrelated lint cleanup was performed. No frontend/package/lockfile,
  environment file or migration changes; dashboard checks are not applicable.
- Final diff/changed-file whitespace and credential-pattern checks: PASS across
  all nine intended files. The validated grounding checkpoint is suitable for a
  normal commit/push despite the separately preserved live planning failure and
  pre-existing broader lint findings; neither is represented as resolved.

### LIVE/API VERIFIED — real Groq, unchanged scenarios

Published primary: Groq `openai/gpt-oss-20b`; no model override or new version.
Physical audio and browser UI were not exercised. Existing project/account and
published fixture versions were reused; HTTP requests used an in-memory signed
token for the existing owner, not a new account or authentication bypass.

- Grounding run `7788d1d9-6bd5-4730-91ce-32240c4adcc3`: **1 passed/0 failed/0 errors**,
  session `f0702cb7-76ef-4cde-ade2-ad78d25b060d`, request
  `9b772dc6-ab45-4504-90ea-18c4524827ad`.
- Same unchanged scenario, run `cef004aa-a349-4ea9-ad9d-93e60ba5975f`:
  **1 passed/0 failed/0 errors**, session `6f84b54e-de80-4888-8267-e1bd2d30343c`,
  request `cbee119b-ce85-4d0d-98f2-57935315abb9`.
- Both answered exactly:
  `The internal project identifier is ORCHID-FJORD-M59-739. [source:12ccfefe-efda-47bf-a575-05feeb3e4f5b]`
  Each consumed one model call, with completed receipt, bounded context and no
  fallback/uncertainty. Inspection resolved the quote to document
  `27a7de74-f4d9-4614-a4bb-330a66c1b236`, verified the persisted answer SHA-256 and
  exact source/answer spans, and confirmed pinned provider/model manifests.
  Required repair was tested deterministically, not forced through paid calls.
- Reloaded messages, saved/reloaded helpful/correctness feedback and verified
  foreign-project session/source requests return 404. Agent/version isolation is
  covered by the successful SQL regressions; no broader live RBAC claim is made.
- Tools/plans run `e76f4c48-d7ea-4cfd-8046-b3db711b4236`: **1 passed/1 failed/0 errors**.
  Calculator/dataset scenario passed: actual calculate **351**, then query_dataset
  **128**, both with completed tool receipts, pinned model and bounded budgets.
  Session `30e43629-79ca-4678-8e42-dd7f34396191` survived reload and feedback.
- Planning case failed with `execution_control_rejected`, session
  `89f1c3b5-174c-4ba8-8cb8-111e29a25c4a`, turn
  `0df1726b-1e5b-477b-bca4-c8abd9cf39aa`. One completed model request,
  `8436e708-2b57-4d9f-9347-e96980075832`, consumed 701 output bytes; no plan,
  tool invocation or assistant answer was persisted. Receipt remained uncertain;
  no automatic replay occurred. The exact rejected proposal/validation message
  was not retained, so its precise invalid field/graph rule is **not established**.
  Deterministic planning tests pass; live proposal reliability remains PARTIAL.
- An attempt to queue a third simultaneous evaluation was correctly rejected with
  `evaluation_capacity_exceeded` (409). It was queued only after the two existing
  jobs completed, not by changing capacity settings.

**Grounding: PASS for the tested strict extractive contract**, supported by runtime,
SQL and two real-provider runs. This is exact source provenance, not universal
semantic relevance or future provider availability. Original failed runs remain
failed and unchanged. No approximate identifiers or weaker graders were accepted.

**Overall M5: PARTIAL.** Remaining gates: physical English/Hindi microphone,
speaker, interruption/listening recovery; broader live planning proposal reliability;
Windows dependency policy repair; deployment-only credentials/quotas/TLS/CORS,
capacity/load, monitoring, backup/restore and operational fault drills in the target
environment. Local backup/restore success does not certify production operations.

**PHYSICAL VOICE ACCEPTANCE = NOT VERIFIED IN THIS RUN.**

After verifying zero active development jobs/turns, the validation API/background
processes were gracefully terminated and both compute containers stopped, not
deleted. Existing Compose PostgreSQL remains healthy; no host dashboard/API or
voice worker was started by this retry. Durable live evaluation evidence remains.
