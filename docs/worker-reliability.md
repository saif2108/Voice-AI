# Worker reliability

Each process registers an immutable UUID, identity, capacity, state and PostgreSQL
clock lease. A heartbeat every five seconds renews a 15-second process lease.
Voice assignments also have 15-second leases and generations. Claims serialize
capacity and session ownership; a takeover increments the generation. Workers may
write only while their assignment, logical worker and process remain valid.

Conversation exchanges, receipt completion, workflow checkpoints and session writes
check the assignment in the transaction containing the write. Provider dispatch and
audio output check authority too. A blocked database heartbeat fails closed; lease
expiry allows another process to recover. External audio already sent cannot be
retracted. Epoch fencing prevents stale database writes, not exactly-once external
side effects. Process retirement preserves assignment generations.

The dispatcher bounds active tasks to capacity and removes completed tasks. It does
not permanently suppress completed rooms. Poll failures back off. A supervised
heartbeat failure terminates the process path rather than quietly leaving orphan
sessions. The single-session diagnostic entrypoint also registers and supervises its
process; use `--serve` for normal operations.

SIGINT/SIGTERM stop admission and mark the process draining. Existing work has a
configurable 15-second grace; tasks are then cancelled, providers closed and leases
released where PostgreSQL is reachable. Compose gives Python services 30 seconds
before hard termination. Native embedding threads cannot be force-cancelled safely;
capacity remains occupied until they return, with supervisor termination as the final
bound. Unfinished jobs recover through their finite leases after restart.

```powershell
uv run --no-sync python -m xymphony_runtime_worker.main --serve
uv run --no-sync python -m xymphony_runtime_worker.background
uv run --no-sync python -m xymphony_runtime_worker.health voice
uv run --no-sync python -m xymphony_runtime_worker.health background
```

Health checks require the recorded PID plus an active, unexpired process registration.
The process check is local to its service container; do not share the health file
between worker replicas. Operations contain process ID, worker ID and assignment
generation for correlation, never metric labels.

A restarted voice process reconnects requested sessions whose claims expired. It
cannot guarantee replay of the last speech/tool turn: inspect its receipt and start
a new turn if uncertain. End or pause a session to clear its room request. An expired
receipt is represented as uncertain; operators must reconcile side effects before
retrying business actions with a new request identity.
