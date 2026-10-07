# Evaluations

Project-scoped datasets contain up to 20 deterministic cases. A queued run pins a
published agent/workflow version and executes through the same AgentRuntime as text
and voice, including configured knowledge and policy-approved tools. Graders include
exact/normalized text, facts, JSON and tool argument checks supported by the API.
Unsafe tools are rejected for evaluation rather than executed under weaker policy.

Run creation returns **202** with queued durable state. The dedicated background
consumer performs work; dashboard polls the run and exposes errors. Default project
admission allows two queued/running evaluations, worker capacity defaults to one, and
each evaluation has a 1,200-second deadline. API request lifetime is not the job
lifetime. Case input, expected criteria, result/error, session and trace are persisted.

The job checkpoint persists the case/session before provider execution. Completed
case results are skipped on recovery; an identical completed receipt can be replayed
without another provider call. An uncertain side effect is recorded as a case error,
never blindly repeated. Result plus cleared checkpoint commit together. Partial
progress survives worker restart. Job ownership/cancellation fences further writes.

Inspect `/v1/projects/{project}/evaluations/runs/{run}` and `/results`; job cancel/retry
uses the project-scoped jobs endpoint. Terminal evaluation artifacts are retained by
default. Explicit EVALUATION_RETENTION_DAYS enables bounded cleanup of terminal
runs/results without deleting conversations. Test adapters in stress/CI runs must be
reported as deterministic adapters; a passing simulated run is not real provider proof.
