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
