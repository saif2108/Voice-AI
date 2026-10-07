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

M5.4
atomic shared execution budgets, capabilities and intent receipts; M5.5 bounded
durable plans; M5.6 grounded citations, filters and structured datasets; M5.7
validated model strategies, voice interruption and feedback; M5.8 scenario
evaluations and complete dashboard integration; M5.9 migration/security/load/
provider/browser/physical voice acceptance remain pending.

Planning/execution/model/grounding contracts currently define configuration only.
Their respective checkpoints must wire and validate the behavior before
claiming acceptance. Extraction physical voice latency/load gates remain pending.
