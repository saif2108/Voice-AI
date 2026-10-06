"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import DashboardShell from "../components/dashboard-shell";
import { projectRequest } from "../lib/api";

type Operation = {
  id: string; trace_id: string; span_id: string; parent_span_id: string | null;
  session_id: string; turn_id: string | null; workflow_run_id: string | null;
  workflow_node_id: string | null; agent_id: string; agent_version_id: string;
  deployment_id: string | null; provider_call_id: string | null; tool_call_id: string | null;
  kind: string; status: string; started_at: string; duration_ms: number;
  error_code: string | null; attributes: Record<string, string | number | boolean>;
};

export default function ExecutionPage() {
  const [operations, setOperations] = useState<Operation[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [traceId, setTraceId] = useState("");
  const [sessionId, setSessionId] = useState("");
  const [status, setStatus] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const selected = operations.find((item) => item.id === selectedId);

  const load = useCallback(async (filters: { trace_id?: string; session_id?: string; status?: string }) => {
    setLoading(true); setError("");
    try {
      const query = new URLSearchParams();
      for (const [key, value] of Object.entries(filters)) if (value) query.set(key, value);
      const response = await projectRequest<{ items: Operation[] }>(`/execution/operations?${query}`);
      setOperations(response.items);
      setSelectedId(response.items[0]?.id ?? "");
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Unable to load execution operations"); }
    finally { setLoading(false); }
  }, []);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const trace = params.get("trace_id") ?? "";
    const session = params.get("session_id") ?? "";
    // eslint-disable-next-line react-hooks/set-state-in-effect -- Initialize browser-only deep-link filters.
    setTraceId(trace); setSessionId(session);
    void load({ trace_id: trace, session_id: session });
  }, [load]);

  function applyFilters(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void load({ trace_id: traceId.trim(), session_id: sessionId.trim(), status });
  }

  return <DashboardShell breadcrumb="Execution" showCreateAgent={false}>
    <div className="mx-auto max-w-[1160px] space-y-6 px-8 py-10">
      <div><h1 className="text-[26px] font-semibold tracking-tight">Execution</h1><p className="mt-1 text-sm text-neutral-500">Investigate session turns, workflow nodes, provider calls, and errors.</p></div>
      <form onSubmit={applyFilters} className="flex flex-wrap items-end gap-3 rounded-lg border p-4">
        <label className="text-xs font-medium">Trace ID<input value={traceId} onChange={(event) => setTraceId(event.target.value)} className="mt-1 block h-9 w-72 rounded border px-2 text-sm" /></label>
        <label className="text-xs font-medium">Session ID<input value={sessionId} onChange={(event) => setSessionId(event.target.value)} className="mt-1 block h-9 w-72 rounded border px-2 text-sm" /></label>
        <label className="text-xs font-medium">Status<select value={status} onChange={(event) => setStatus(event.target.value)} className="mt-1 block h-9 rounded border px-2 text-sm"><option value="">All</option><option value="ok">OK</option><option value="error">Error</option></select></label>
        <button type="submit" disabled={loading} className="h-9 rounded bg-neutral-950 px-4 text-xs text-white disabled:opacity-50">Search</button>
      </form>
      {error && <p role="alert" className="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}</p>}
      <div className="grid gap-5 lg:grid-cols-[1fr_360px]">
        <section className="overflow-hidden rounded-lg border"><h2 className="border-b p-4 text-sm font-semibold">Operations</h2>
          {loading ? <p role="status" className="p-4 text-sm text-neutral-500">Loading operations…</p> : operations.length === 0 ? <p className="p-4 text-sm text-neutral-500">No operations match these filters.</p> :
            <div className="max-h-[650px] divide-y overflow-auto">{operations.map((item) => <button type="button" key={item.id} onClick={() => setSelectedId(item.id)} className={`flex w-full items-center gap-4 px-4 py-3 text-left text-xs hover:bg-neutral-50 ${selectedId === item.id ? "bg-neutral-100" : ""}`}>
              <span className="w-28 shrink-0 font-medium">{item.kind}</span><span className={`w-12 shrink-0 ${item.status === "error" ? "text-red-700" : "text-green-700"}`}>{item.status}</span><span className="min-w-0 flex-1 truncate text-neutral-500">{item.session_id.slice(0, 8)} · {item.workflow_node_id ?? item.attributes.model ?? item.trace_id.slice(0, 8)}</span><span className="shrink-0 tabular-nums">{item.duration_ms} ms</span>
            </button>)}</div>}
        </section>
        <aside className="rounded-lg border p-4 text-xs"><h2 className="mb-4 text-sm font-semibold">Details</h2>{!selected ? <p className="text-neutral-500">Select an operation.</p> : <dl className="space-y-3 break-all">
          <div><dt className="text-neutral-500">Trace</dt><dd>{selected.trace_id}</dd></div><div><dt className="text-neutral-500">Span / parent</dt><dd>{selected.span_id} / {selected.parent_span_id ?? "root"}</dd></div>
          <div><dt className="text-neutral-500">Session</dt><dd><Link className="underline" href="/sessions">{selected.session_id}</Link></dd></div><div><dt className="text-neutral-500">Turn</dt><dd>{selected.turn_id ?? "—"}</dd></div>
          <div><dt className="text-neutral-500">Agent version</dt><dd>{selected.agent_version_id}</dd></div><div><dt className="text-neutral-500">Deployment</dt><dd>{selected.deployment_id ?? "—"}</dd></div>
          <div><dt className="text-neutral-500">Workflow run / node</dt><dd>{selected.workflow_run_id ?? "—"} / {selected.workflow_node_id ?? "—"}</dd></div>
          <div><dt className="text-neutral-500">Provider / tool call</dt><dd>{selected.provider_call_id ?? "—"} / {selected.tool_call_id ?? "—"}</dd></div>
          <div><dt className="text-neutral-500">Started / latency</dt><dd>{new Date(selected.started_at).toLocaleString()} / {selected.duration_ms} ms</dd></div>
          <div><dt className="text-neutral-500">Error</dt><dd>{selected.error_code ?? "—"}</dd></div>
          <div><dt className="text-neutral-500">Attributes</dt><dd><pre className="mt-1 whitespace-pre-wrap rounded bg-neutral-50 p-2">{JSON.stringify(selected.attributes, null, 2)}</pre></dd></div>
        </dl>}</aside>
      </div>
    </div>
  </DashboardShell>;
}
