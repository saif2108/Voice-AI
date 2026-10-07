# Observability

API, voice and background workers use structured JSON logs with bounded safe fields.
Request/trace/project/session/turn/version/deployment/process/worker/generation and
provider call identifiers correlate failures. Exceptions expose category/type rather
than raw provider bodies, prompts, tokens or SQL parameters.

Operation summaries flow through a bounded process queue (default 512), independent
short SQL transactions and controlled dropping. Export failure never fails a turn.
Shutdown discards queued observations and gives the in-flight write a bounded join;
SQL timeouts bound that write. Persisted operations are eventually visible, so a
missing immediate trace is not evidence of a missing execution. Tests can flush the
exporter explicitly. OTel spans remain available through the runtime integration;
no external collector is required/provisioned.

`/v1/metrics` is disabled unless METRICS_TOKEN is configured and requires its Bearer
token. It exposes fixed-label HTTP/operation sum/count latency, failures, admission
rejections, process capacity/draining, active voice, assignment generations/recovery,
job depth/age/duration, provider slots, checked-out connections and telemetry
export/drop/failure counters. IDs and user inputs are never metric labels.

Process counters require scraping each instance. Database gauges describe the shared
ledger and must not be summed across replicas. Assignment generation sums and job
records are retained gauges, not permanent lifetime counters after retention. Summary
latency is mean-capable, not a percentile histogram. Benchmark results are documented
separately; no production capacity or cost estimate is fabricated.

Use the project-scoped `/execution/operations` endpoint to inspect actual worker ID,
process ID and assignment epoch on a failed session. Filter by trace/session/turn,
provider call or workflow context and use bounded limits. Retention defaults to 30
days; see [operations](operations.md) for alerting and cleanup responsibilities.
