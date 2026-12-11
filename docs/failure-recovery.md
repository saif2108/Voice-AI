# Failure recovery

| Failure | Durable behavior | Operator action |
| --- | --- | --- |
| API unavailable | Persisted sessions remain; in-flight turn may be uncertain | Restart, check readiness, replay only a completed identical keyed request |
| PostgreSQL unavailable | Heartbeats/writes fail closed; readiness 503; finite leases expire | Restore connectivity, verify schema/vector, restart supervised workers |
| Voice worker killed | Assignment expires, next claim increments epoch; stale writes rejected | Inspect receipt and workflow checkpoint; reconnect, avoid replaying ambiguous tools |
| Background worker killed | Running job lease expires and next claim increments generation | Restart consumer; verify attempt/checkpoint and generation activation |
| Provider 429 | Shared cooldown rejects additional work; no retry storm | Wait for account cooldown; reconcile ambiguous turn before a new request |
| Provider partial stream/timeout | Turn fails/uncertain; no completed exchange fabricated | Surface error; try a fresh turn after checking side effects |
| Indexing fails/cancelled | Last active generation remains; failed job visible | Repair environment/input, explicitly retry valid failed generation |
| Required retrieval fails | No LLM grounded answer; explicit knowledge error | Verify active/pinned generation, model cache, DB timing and resource admission |
| Telemetry sink fails | Bounded queue drops/failures; runtime continues | Restore sink and inspect drop counters; missing traces are not execution success |
| Migration fails | PostgreSQL transactional DDL rolls back where supported; readiness fails | Preserve DB/logs, inspect revision, repair forward or restore backup to a new DB |

Do not use `alembic stamp`, downgrade, manual schema edits, database recreation or
blind request replay to hide failures. Do not make provider exceptions disappear by
returning invented success. Probe health, readiness, worker registration, assignment,
receipt and job ledger separately before restarting all services.

Restore to a new database and verify product records and retrieval before redirecting
traffic. Stop admission and drain writers before switching. A published version's
knowledge snapshot remains pinned after reindex; create/publish a new version to adopt
new corpus generations. Native thread cancellation does not terminate model work;
supervisor hard termination is the documented final shutdown bound.
