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
migrations before execution. The browser text-session resume journey was
validated against the local dashboard and API; realtime voice resume remains
deferred for manual validation.

## Dashboard integration

The dashboard merge is present. The Playground restores sessions from the
URL, loads persisted messages, distinguishes paused and terminal sessions,
and exposes Pause, Resume, and End actions. The session list opens a session
in the Playground and shows its pinned versions and timestamps. A new session
can select a published workflow version. The backend rejects a workflow whose
tools or knowledge bases are unavailable to the published agent version.

The Workflows page provides a React Flow canvas for all seven executable node
types, node configuration, drag or form-based edge creation, draft saving,
server validation, publication, and deletion of unused workflows. A workflow
with a session pinned to any version cannot be deleted. Published versions
are read-only; a new
draft clones the latest version. The session inspection page displays persisted
node progress and run errors. Browser validation exercised a Start → LLM → End
workflow with a Groq agent, persisted a completed run, paused and resumed the
same session after refresh, and rejected a cross-project session URL. Real
LiveKit reconnection testing is deferred.

Template variables use the runtime syntax `${input}` and `${last}`. The
editor's LLM, RAG, and Transform defaults use that syntax. An earlier browser
draft used `{input}` and sent that literal text to Groq; a corrected published
version answered the live arithmetic question and its completed run persisted.

## Migration coordination

The separately reported `0009_reconcile_agent_version_tools.py` does not
exist in the repository history, local Git objects, or advertised remote refs.
The tracked `0004_p4_tool_management` migration already creates
`agent_version_tools`. A disposable PostgreSQL database at revision 0008 has
the same association columns, primary key, and foreign keys as the current
SQLAlchemy model, with no autogenerate difference for that table or
`tool_definitions`. No authoritative 0009 contents or additional tool schema
change could be established. Therefore `0010_session_workflows` follows the
last actual revision, `0008_auth_rbac`; no placeholder 0009 is added. Fresh,
0008-to-head, and 0008 → head → 0008 → head upgrades passed on disposable
pgvector databases. The shared development database was upgraded from 0008 to
0010 with its existing sessions retained. Other
pre-existing model/migration drift reported by Alembic autogenerate is outside
the missing tool-association revision and must be evaluated separately before
using autogenerate for future migrations.
