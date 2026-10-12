# Validation actually executed

Starting branch main, clean HEAD `c44ed145f3b8f3b102baa2fff4d80477ec5e4993`. Final commit identifiers are reported separately after commit/push; no credentials or private setup scripts are included.

| Check | Result |
|---|---|
| Initial Windows unit suite |821 passed,1 warning|
| Focused Linux indexing/upload/grounding integration |20 passed|
| Focused text-turn integration after quota fix |5 passed|
| Groq provider unit tests |21 passed|
| Response-text/embedding/Groq focused tests |49 passed|
| Planning/grounding focused after synthesis fix |32 passed|
| Final Linux unit+integration suite |1009 passed,7 skipped,17 existing warnings;250.90s|
| Strict Linux mypy |174 source files, no issues|
| Scoped Ruff changed Python code/tests |PASS|
| Dashboard ESLint |0 errors,1 existing set-state-in-effect warning at agents/[id]/voice/page.tsx:110|
| Dashboard TypeScript npx --no-install tsc --noEmit |PASS|
| Dashboard production Webpack build |PASS; separate private source copy using existing dependencies, no installation|
| PowerShell startup helper AST |0 parse errors|
| API health/ready, background/voice probes |200/200, exit0/0|
| Actual LiveKit connect |connected,1 remote worker participant; no audio input|
| Actual English/Hindi TTS |26750 /31208 PCM bytes; not operator-heard proof|
| Real required evaluations |tool2/2, grounding3/3, memory scenario1/1, fresh planning scenario1/1|
| Git diff whitespace check |PASS|

The full suite uses the isolated **xymphony_test** DB on Docker5433 and existing test fixtures. Its standard migration/restore regressions operate only on isolated test databases; no development DB migration or manual schema/data edits were performed. Provider fixtures in controlled tests remain fixtures, not fabricated live acceptance. Seven optional external-service tests were skipped by the existing suite; this does not waive physical acceptance.

Earlier failures are retained: first broad suite1006 passed/1 failed/7 skipped because the old fallback assertion expected502 after quota classification changed to429. During correction, an intermediate focused run had2 failed/30 passed due editing the wrong timeout assertion; the timeout assertion was restored and the actual rate-limit assertion corrected, then11 model-strategy tests passed. No retry/fallback guard or test expectation for a genuine timeout was weakened. The first live planning scenario failed at final synthesis; the fresh scenario passed after the explicit no-tools phase instruction. Invalid proposal/graph failures remain acceptance FAIL and are not erased by regression green.

## Scoped code changes

- packages/rag/src/xymphony_rag/embeddings.py: typed safe initialization category and permanent native/import failure classification; original cause chain retained.
- apps/runtime-worker/src/xymphony_runtime_worker/background.py: safe exception/cause/stage fields, meaningful persisted category, no futile retry for classified permanent dependency errors.
- apps/api/src/xymphony_api/logging.py: preserve safe exception/cause/provider fields through JSON formatting; no raw exception bodies.
- apps/api/src/xymphony_api/text_turn.py: actual provider rate limits return actionable429/provider_rate_limited.
- packages/providers/src/xymphony_providers/groq_llm.py: allowlisted safe stream failure diagnostics.
- packages/agent-runtime/src/xymphony_runtime/response_text.py: preserve valid JSON object/array literals through Markdown normalization.
- packages/agent-runtime/src/xymphony_runtime/runtime.py: no-tools synthesis/repair phase made explicit and included in context budgeting; proposal protocol kept separate.
- Regression tests: embedding/worker failure, text-turn quota, fallback status, valid JSON literal preservation, final planning request phase.
- scripts/start-local-python.ps1: reproducible existing-image/offline-cache Linux startup with read-only source/cache, correct in-process DB routing, reuse checks and health probes.
- This run directory: synthetic resource/evidence directory, unchanged original95 case IDs, status table and operator voice script.

No frontend code, schemas, migrations, dependencies, lockfiles or `.env` files were changed. New disposable records were created through supported API/UI; an unpublished scratch UI agent and empty CRUD resources were deleted through supported APIs. Original user documents/jobs and existing unrelated agents were preserved. Failed old plans/evaluation evidence were retained, not replayed or rewritten.
