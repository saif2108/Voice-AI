# Tools Design

**Status:** Phase 0. **Not in Prototype 1.** Horizon: **NEAR** (P2).  
**LLM is not the system of record.** Tools are.

---

## 1. Abstraction

A **Tool** is a named, schema-validated, permissioned, auditable function the **runtime** executes.

Kinds: REST, GraphQL, Python (sandboxed **LATER**), webhook, MCP, database (parameterized only), internal Xymphony service.

AgentVersion binds **ToolVersion IDs** (allowlist). The model cannot call an unbound tool.

---

## 2. ToolVersion fields

| Field | Purpose |
| --- | --- |
| name, description | LLM selection |
| input_schema / output_schema | JSON Schema |
| permissions | RBAC + data classes |
| auth_ref | pointer to provider_configs / secret |
| timeout_ms | default 10000 (current runtime uses a validated executor-level deadline) |
| retry_policy | only if `idempotent=true` |
| idempotency | key = `tool_call_id` |
| side_effect_class | `read` \| `write` |
| audit | write tools always audit |

---

## 3. Execution flow

```
LLMResponse.tool_calls
  → validate name ∈ allowlist
  → validate arguments vs schema
  → policy checks (escalation, amount caps as deterministic predicates)
  → ToolExecutor.execute(cancel; executor deadline)
  → ToolResult event
  → LLM continues with result
```

**Bad:** model says “refund issued” without a tool.  
**Good:** `refund.execute` returns `{refunded: true, id}` then the model narrates.

---

## 4. Security

| Risk | Mechanism |
| --- | --- |
| SSRF | Allowlist hosts, block link-local, DNS rebinding checks, no file:// |
| Prompt injection → exfil | Tools that send outbound HTTP get destination allowlist; no “fetch any URL” tool by default |
| Tool poisoning (MCP) | Pin server hashes/versions; sandbox; review UI |
| Secrets in arguments | Redact logs; schema `writeOnly` |
| Confused deputy | Tenant credentials per org; no global Slack token |
| Python UDF | Not in P2 unless isolated process + no network; prefer HTTP |

See [security.md](security.md).

---

## 5. MCP (NEAR)

MCP servers are **adapters** producing ToolVersions. Same executor gate. Do not let MCP bypass allowlists.

---

## 6. Failure

Runtime timeout behavior: `ToolResult.success=false`, `error_code=timeout`.
Cancellation uses `error_code=cancelled`. The 10-second default deadline covers
handler invocation and completion after argument validation; parsing and validation
are outside it. The runtime passes timeout failures to the LLM as tool results and
stops the turn on cancellation. Cancellation takes precedence when observed at
handler completion. Runtime may let LLM retry **read** tools; **write** tools require
new `tool_call_id` and idempotency store.

`ToolExecutor` and `AgentRuntime` allow an executor-level timeout override; non-finite,
zero, and negative values are rejected. Synchronous handlers run in an asyncio worker
thread so they do not block the runtime event loop. Timeout or cancellation stops
waiting for that worker but cannot force already-running Python code to stop. Async
handlers receive task cancellation and must cooperate to release resources. If a
coroutine suppresses cancellation, the executor returns after a short cleanup grace
period and retains the task until it exits, consuming any eventual exception; late
results are ignored. Future network handlers must also configure socket/connect/read
deadlines and close resources on cancellation; executor cancellation cannot forcibly
close an adapter's unmanaged resources.

Handler exception text is redacted by default (exception type only) because adapters
may include credentials or response data in exception messages. Only trusted tools
whose messages are known safe should opt in to exposing exception details.


---

## 7. Testing

Schema reject; SSRF suite; timeout; cancel; idempotent double-call.

---

## 8. Not in P1

No executor. Do not “quickly” add a hardcoded refund function in the runtime loop.
