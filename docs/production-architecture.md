# Production architecture (M4)

The control plane is FastAPI and the Next.js dashboard. The voice dispatcher and
background consumer are independently supervised Python processes. PostgreSQL 16
with pgvector stores product state, worker leases, turn receipts and durable jobs.
LiveKit Cloud transports audio; AssemblyAI transcribes; the configured Groq/OpenAI
adapter generates responses; ElevenLabs synthesizes speech. Redis/ARQ, MinIO,
Kubernetes and a self-hosted LiveKit server are not production dependencies.

## Execution boundaries

A session pins a published agent version, configuration hash and optional workflow.
Publication freezes tool associations and indexed document generations. Tool
permissions, organization/project scope and HTTP tool destination restrictions remain
deterministic server checks; retrieved text and the model cannot grant permission.

Text turns use the same AgentRuntime and turn receipt boundary as voice. An HTTP
`Idempotency-Key` replays a completed answer only for identical input. Concurrent
turns, mismatched requests and uncertain previous executions return conflict. User
and assistant messages commit with the completed receipt in one transaction.
External provider/tool/audio side effects are not exactly once: a crash after a
side effect but before commit is **uncertain**, and is never automatically replayed.

## Durable work

Document upload stores extracted text and queues a `document_index` job. A separate
consumer claims work using PostgreSQL `FOR UPDATE SKIP LOCKED`, a 30-second lease,
monotonically increasing generation and at most three automatic attempts. Failed
transient work backs off; poison work terminates. Cancellation revokes write authority.

A reindex builds a fresh generation outside a database transaction. The final
transaction checks ownership and publishes chunks, active generation and completed
job together. A failed/cancelled attempt retains the previous active generation.
Published versions retain their pinned generation. Knowledge deletion is restricted
when published versions still reference it. User knowledge is not age-deleted.

Evaluation jobs pin cases and versions. A case/session checkpoint is persisted
before the provider call. Completed cases are skipped on recovery; unresolved turn
receipts prevent replay of an ambiguous side effect. Individual case failures are
recorded honestly. Evaluation duration and concurrent project runs are bounded.

## Budgets and RAG

Default process capacity: voice two sessions, background one job. PostgreSQL defaults
are five pooled plus five overflow connections, five-second checkout/connect,
15-second statement and three-second lock deadlines. Production template disables
overflow. Sum budgets across all replicas before provisioning PostgreSQL.

Provider limits are account-wide PostgreSQL slots keyed by a credential hash: Groq
four, OpenAI four, STT two, TTS two. The default provider deadline is 60 seconds;
429 adds a 30-second cooldown. SDK implicit LLM retries are disabled. Expired slots
recover after a killed process; no automatic side-effect replay occurs.

RAG initializes the embedding model once per process under a lock. The English
`BAAI/bge-small-en-v1.5` model is pinned to commit
`5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`, producing 384 dimensions. One encode runs
per process; at most two retrieval native tasks exist, and a timed-out caller retains
its task's capacity until native work exits. Runtime retrieval allows 15 seconds;
model warmup has a separate deadline. Changing the embedding model requires an
explicit dimensional/migration/reindex plan. Hindi voice does not establish Hindi
retrieval quality for this English model.

Optional knowledge may degrade to a plain answer. `require_knowledge=true` requires
indexed knowledge at publish time and emits `knowledge_unavailable` on timeout,
failure or no matching results before calling the LLM. It never reports grounding
when retrieval failed. Weighted hybrid SQL retains tenant and generation filters.
The tested candidate-query experiment did not prove HNSW use or improve tail latency
and was removed; no large-corpus production performance claim is made.

Recent runtime history is bounded to 200 messages and token budgeting defaults to
8,192 input/4,096 output (hard caps 64,000/8,192). Persistent conversations are retained.
Management endpoints page results; selectors read bounded pages with an explicit
10,000-item limit rather than silently presenting an incomplete list.

See [worker reliability](worker-reliability.md), [operations](operations.md),
[deployment](deployment.md) and [backup/restore](backup-restore.md).
