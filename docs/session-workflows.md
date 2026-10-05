# Persistent sessions and workflows

## Session lifecycle

The `sessions` row is the logical conversation. It is pinned to one published
agent version and, when selected, one published workflow version. The browser,
LiveKit room, and voice worker are temporary attachments. A worker disconnect
does not change the session ID or its conversation history.

| Status | Meaning | Next action |
| --- | --- | --- |
| `initializing` | Created or explicitly resumed; no turn has completed yet | Text turn or voice attachment |
| `active` | Runtime has handled the session | Stop, continue, or complete |
| `paused` | User stopped or realtime attachment detached | Resume or request a fresh voice token |
| `completed` | User permanently ended the session | Read history only |
| `failed` | Unrecoverable session failure | Read history; create a new session |
| `terminated` | Legacy terminal state | Read history; create a new session |

`POST /v1/projects/{project_id}/sessions/{id}/stop` pauses the logical session,
clears its room, and preserves messages. `resume` moves a paused session to
`initializing`. Repeated stop/resume calls are idempotent. `complete` is
permanent. All routes use project membership checks, and cross-project IDs
return 404. A voice-token request on a paused session resumes it and allocates
a fresh room. The worker polls its assignment and shuts down when that room is
cleared or replaced. It keeps the original agent version and loads the
conversation through the existing context budget and summary logic.

## Workflow definitions

Workflows belong to a project. Each version stores a graph of typed nodes and
edges. Drafts may be incomplete while edited. The publish route validates the
whole graph and makes the version immutable. A new draft copies the latest
graph and gets the next version number. Sessions accept an optional
`workflow_version_id`; it must be published and in the same project. A session
never silently switches workflow or agent versions.

The supported executable nodes are:

| Node | Configuration | Runtime behavior |
| --- | --- | --- |
| `start` | none | Enters the graph |
| `end` | optional `value` template | Completes the run |
| `llm` | `prompt` template | Uses the session's published agent provider and model through AgentRuntime |
| `rag` | `query` template, optional `limit` 1–20 | Queries the agent version's attached knowledge bases through the existing retriever |
| `tool` | `tool_name`, `arguments` object | Uses the agent version's enabled tool registry and ToolExecutor |
| `condition` | `variable`, `equals` | Takes the `true` or `false` edge by exact JSON value comparison |
| `transform` | `template` | Expands variables into text without executing code |

Templates interpolate `${input}`, `${last}`, or prior node IDs. Missing
variables fail the run explicitly. The graph validator requires one start,
at least one reachable end, valid references and configurations, labelled
condition branches, and no cycles. Node types requiring human approval,
handoff, parallel fan-out, or sub-agents are not exposed as executable yet.

## Workflow runs

The runtime creates a `workflow_runs` row at the first turn and saves a
checkpoint after each node. The row records the pinned workflow version,
current node, completed nodes, outputs, variables, error, and timestamps.
Checkpoints commit independently of the browser or voice connection. A
cancelled RAG/LLM step pauses at the unfinished node. A cancelled tool step
fails instead of silently rerunning a potentially side-effecting tool. A
paused run only accepts a retry of its original input; a different message
returns an explicit error without attributing the prior answer to that message. A
completed run is retained, and a later user turn starts a new run under the
same session. The API exposes run history at
`GET /v1/projects/{project_id}/sessions/{id}/workflow-runs`.

The LLM, RAG, and tool adapters reuse AgentRuntime, the existing retriever,
and ToolExecutor. The final workflow answer is the assistant message saved
with the original user utterance. Voice transcripts pass through the same
runtime path; TTS receives the final answer.

## Local validation

From the repository root, run `uv run pytest tests/unit tests/integration -q`,
`uv run ruff check ...` for touched Python paths, and `uv run mypy`. Integration
tests use the configured isolated PostgreSQL test database and apply Alembic
migrations before execution. The browser builder and realtime resume journey
still require manual validation against running services.

## Frontend integration handoff

The following integration work should be made after the separately owned
dashboard changes are committed and synchronized:

1. In the Playground session selector, keep the selected session ID in the
   URL, load `GET /sessions/{id}/messages`, and show `paused` distinctly from
   `completed` or `failed`. This overlaps Person 2's current Playground edits.
2. Add Stop, Resume, and Complete actions using the project-scoped POST routes
   above. Resume keeps the same session ID and pinned version. Start Voice
   requests `/sessions/{id}/voice-token`; it also resumes a paused session and
   returns a fresh room. Replace the old “create a new session” message for
   paused sessions. This overlaps the Playground and `voice-session.tsx`.
3. In session history, show `updated_at`, `created_by` where useful, pinned
   agent/workflow versions, a conversation preview, an Open action, and a
   Resume action. Use `GET /sessions/{id}/workflow-runs` to show node progress.
   This overlaps Person 2's session and navigation work.
4. Add a visual workflow builder with React Flow in a new route. The backend
   supports `POST/GET /v1/projects/{id}/workflows`,
   `GET/PATCH /workflows/{id}`, `POST/GET /workflows/{id}/versions`,
   `GET/PUT /versions/{version_id}` (the PUT body is the graph directly), and
   POST `validate`/`publish` under that version. Draft graphs may be saved
   before they are valid; publish returns a conflict with validation errors.
   Offer only the seven executable node types in the table above. A condition
   node needs separate `true` and `false` outgoing edges.
5. At session creation, pass optional `workflow_version_id` with the existing
   `agent_id` and optional `agent_version_id`. The API rejects a workflow whose
   tools or knowledge bases are unavailable to that published agent version.
6. Add navigation to the builder after Person 2's `dashboard-shell.tsx` is
   merged. React Flow's stylesheet must load after Tailwind's stylesheet; the
   shared `globals.css` is currently owned by Person 2. Run browser keyboard,
   drag/connect, save/reload, publish, and session execution checks.

No dashboard files were modified as part of this backend handoff.

## Migration coordination

This checkout did not contain the separately reported untracked
`0009_reconcile_agent_version_tools.py` file. Therefore
`0010_session_workflows` currently declares `0008_auth_rbac` as its parent so
isolated integration tests can migrate. Before merging or applying it to the
shared development database, inspect the actual 0009 revision, update the
`down_revision` of 0010 to that revision, and verify Alembic has one head.
The 0009 file must not be overwritten.
