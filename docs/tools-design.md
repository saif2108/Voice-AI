# Tools Design

**Status:** Design reference. The executor and bounded HTTPS tool are implemented; control-plane policy wiring and secret-backed authentication are not.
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

### Secure outbound HTTP tool

`create_http_tool` creates a normal `Tool`, so requests pass through the same
registry, schema validation, timeout, cancellation, and result normalization as
other handlers. Each tool requires an explicit host allowlist; ports default to
443 and may be narrowed or explicitly extended at construction. The model supplies
an HTTPS URL, method (`GET`, `HEAD`, `OPTIONS`, `POST`, `PUT`, `PATCH`, or
`DELETE`), string headers, string query parameters, and an optional JSON body.
GET and HEAD bodies, URL credentials/fragments, unsafe transport headers, and
credential-like headers are rejected. No secret reference or authentication
integration exists in the current runtime, so HTTP tools do not accept credentials.

The HTTP tool accepts HTTPS only, verifies TLS certificates, disables environment
proxy settings, and does not use cookies. Allowlist matching uses normalized exact
hostnames and allowed ports. Optional organization/project bindings are checked
against the runtime's existing tool context. A global unscoped tool has a
deployment-wide host policy; tenant-specific policies must use appropriately
scoped tool instances/registries. The runtime does not resolve policy from the
control plane, and user-level policy is not available in the current context.

Before connecting, literal IPs and all DNS answers are checked; any non-public,
reserved, multicast, loopback, private, unspecified, or link-local address rejects
the destination. Known cloud metadata IPs and hostnames are blocked explicitly.
IPv4-mapped IPv6 is classified as IPv4. The validated DNS answers
are returned directly by an aiohttp resolver to its connector, with DNS caching
disabled, so the connection does not perform a second independent lookup. TLS
still validates the requested hostname. Redirects are not followed automatically:
each of up to five hops is parsed, allowlist-checked, resolved, and address-checked
again. Redirects must remain same-origin to avoid forwarding request data to a
different host; HTTPS downgrade, disallowed destinations, and loops fail. 301/302
POST and 303 requests switch to GET without a request body.

Responses are streamed and capped at 1 MB (configurable downward per tool).
Oversized declared or streamed bodies fail without returning partial success.
Text/JSON/XML content is decoded strictly as UTF-8; other or invalid UTF-8 bodies
are returned as base64. The result preserves HTTP status and only content type and
length response headers. Non-2xx status codes are still HTTP responses and are
returned as successful tool executions with the status intact. HTTP errors do not
include request URLs, headers, bodies, or transport exception text. Logs contain
the allowlisted host, method, status or normalized exception category, and duration;
they exclude URL paths/queries and payloads. The 1 MB cap means output can still
be large, but is finite and bounded by the tool result contract.

URL, header, query, and destination-policy rejections use
`ToolErrorCode.VALIDATION_FAILED`; network and oversized-response failures use
`EXECUTION_FAILED`; the existing executor normalizes its deadline and cancellation
as `TIMEOUT` and `CANCELLED`. HTTP 4xx/5xx responses remain successful transport
results and carry their status code in the structured result and output text.
Request headers are capped at 64 entries/32 KB, query parameters at 100 entries/8
KB encoded, and JSON request bodies at 1 MB.

Each invocation creates a short-lived client session (reused across its same-origin
redirects), disables cookies and ambient proxy configuration, and closes its
response and connector on completion, timeout, cancellation, or size failure.

The executor deadline also bounds DNS, connection, response-header, and body waits.
Cancellation closes the active response/session. The operating-system DNS lookup
behind Python's event-loop resolver may continue in its worker thread after its
awaiting task is cancelled; Python cannot forcibly terminate that lookup, but its
discarded result cannot initiate an HTTP connection.


---

## 7. Testing

Schema reject; SSRF suite; timeout; cancel; idempotent double-call.

---

## 8. Deferred capabilities

MCP, workflows, database tools, arbitrary file persistence, authentication secrets,
and control-plane tool policy management are outside the current HTTP tool boundary.
