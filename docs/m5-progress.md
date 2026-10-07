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

## Next checkpoints

M5.2 durable memory lifecycle and SQL recall; M5.3 durable extraction; M5.4
atomic shared execution budgets, capabilities and intent receipts; M5.5 bounded
durable plans; M5.6 grounded citations, filters and structured datasets; M5.7
validated model strategies, voice interruption and feedback; M5.8 scenario
evaluations and complete dashboard integration; M5.9 migration/security/load/
provider/browser/physical voice acceptance remain pending.

Memory/planning/execution/model/grounding contracts currently define the pinned
configuration foundation. Storing those fields does not prove their runtime
implementation or acceptance. Their respective checkpoints must wire and
validate the behavior before exposing them as completed features.
