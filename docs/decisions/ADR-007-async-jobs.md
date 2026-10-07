# ADR-007: PostgreSQL durable jobs for M4

- Status: Accepted; supersedes the unimplemented Phase 0 ARQ/Redis proposal
- Updated: 2026-10-07

## Decision

Use a PostgreSQL job ledger with a dedicated independently supervised consumer for
document indexing and evaluations. Claims use FOR UPDATE SKIP LOCKED, finite leases,
worker identity, generations, bounded attempts, backoff and fenced checkpoints.
Retention is an explicit bounded operator maintenance job. PostgreSQL already holds
product state and generation publication; this avoids a second queue consistency
boundary and new Redis operations for the current deployment size.

ARQ, Celery, Redis and MinIO are not active dependencies of M4. In-process FastAPI
background tasks cannot provide durable ownership/recovery. Exactly-once external
provider/tool execution is not promised; uncertain receipts prevent blind replay.

Reconsider a separate queue only after measured PostgreSQL contention/fairness or
operational throughput requirements justify it. Preserve the execution/receipt
contract and tenant scope if migrating infrastructure later.
