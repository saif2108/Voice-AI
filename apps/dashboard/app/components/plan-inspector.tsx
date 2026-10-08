"use client";

import { useEffect, useRef, useState } from "react";
import { projectRequest } from "../lib/api";

type PlanDefinition = { schema_version: number; summary: string; graph: { nodes: { id: string; type: string; config: Record<string, unknown> }[]; edges: unknown[] } };
type Plan = { id: string; revision: number; status: string; definition: PlanDefinition; checkpoint: { current_node_id: string | null; completed_node_ids: string[]; outputs: Record<string, unknown>; error_code: string | null }; steps: { step_id: string; status: string; attempt: number }[] };

export default function PlanInspector({ sessionId, canWrite }: { sessionId: string; canWrite: boolean }) {
  const [plans, setPlans] = useState<Plan[]>([]);
  const [selected, setSelected] = useState<Plan | null>(null);
  const [proposal, setProposal] = useState("");
  const [offset, setOffset] = useState(0);
  const [more, setMore] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loaded, setLoaded] = useState(false);
  const generation = useRef(0);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- A different session must not display the previous session's execution data.
  useEffect(() => { generation.current += 1; setPlans([]); setSelected(null); setMore(false); setOffset(0); setError(""); setNotice(""); setLoaded(false); }, [sessionId]);
  function choose(plan: Plan) { setSelected(plan); setProposal(JSON.stringify(plan.definition, null, 2)); }
  async function load(next = 0) {
    if (!sessionId || busy) return;
    setBusy(true); setError("");
    const requestedGeneration = generation.current;
    try {
      const result = await projectRequest<Plan[]>(`/plans?session_id=${sessionId}&offset=${next}`);
      if (requestedGeneration !== generation.current) return;
      setPlans(current => next ? [...current, ...result] : result);
      setLoaded(true);
      setOffset(next + result.length); setMore(result.length === 20);
      if (!next) setSelected(null);
    } catch (e) { if (requestedGeneration === generation.current) setError(e instanceof Error ? e.message : "Unable to load plans."); }
    finally { setBusy(false); }
  }
  async function act(action: "cancel" | "recover" | "replan") {
    if (!selected || !canWrite || busy) return;
    setBusy(true); setError(""); setNotice("");
    const requestedGeneration = generation.current;
    try {
      const body = action === "replan" ? JSON.stringify({ expected_revision: selected.revision, definition: JSON.parse(proposal) }) : undefined;
      const result = await projectRequest<Plan>(`/plans/${selected.id}/${action}`, { method: "POST", body });
      if (requestedGeneration !== generation.current) return;
      setPlans(current => current.map(plan => plan.id === result.id ? result : plan)); choose(result);
      setNotice(action === "cancel" ? "Plan cancelled. Dispatched work may already have taken effect." : "Plan is paused and ready. Resend the original /plan task in its session; the original budget and deadline remain.");
    } catch (e) { if (requestedGeneration === generation.current) setError(e instanceof Error ? e.message : "Unable to update plan."); }
    finally { setBusy(false); }
  }
  return <div className="space-y-3 rounded-xl border bg-white p-5">
    <h2 className="text-lg font-semibold">Action plans</h2>
    <p className="text-sm text-neutral-600">Enable explicit planning in the published policy, then send /plan followed by a task in Playground. Ordinary messages stay direct. Plans show actions and results; they contain no private model reasoning.</p>
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
    {notice && <p role="status" className="text-sm text-neutral-600">{notice}</p>}
    <button type="button" disabled={!sessionId || busy} className="rounded-md border px-3 py-2 text-sm disabled:opacity-50" onClick={() => void load()}>Load session plans</button>
    {busy && <p role="status" className="text-sm text-neutral-600">Loading or updating plan…</p>}
    {loaded && !busy && plans.length === 0 && <p className="text-sm text-neutral-500">No plans in this session.</p>}
    <div className="space-y-2">{plans.map(plan => <button type="button" key={plan.id} className="block w-full rounded-md border p-3 text-left text-sm" onClick={() => choose(plan)}>{plan.definition.summary} | {plan.status} | revision {plan.revision}</button>)}</div>
    {more && <button type="button" disabled={busy} className="rounded-md border px-3 py-2 text-sm" onClick={() => void load(offset)}>Load older plans</button>}
    {selected && <div className="space-y-3 rounded-md border p-3">
      <p className="break-all text-xs">Execution: {selected.id} | Current step: {selected.checkpoint.current_node_id ?? "none"} | Error: {selected.checkpoint.error_code ?? "none"}</p>
      <ol className="space-y-2 text-sm">{selected.definition.graph.nodes.map(node => <li key={node.id}>{node.id}: {node.type} | {selected.steps.find(step => step.step_id === node.id)?.status ?? (selected.checkpoint.completed_node_ids.includes(node.id) ? "completed" : "queued")}</li>)}</ol>
      <details><summary className="cursor-pointer text-sm">Committed step results</summary><pre className="overflow-x-auto whitespace-pre-wrap break-all text-xs">{JSON.stringify(selected.checkpoint.outputs, null, 2)}</pre></details>
      <p className="text-xs text-neutral-600">Recovery is allowed only between steps. Uncertain dispatched effects cannot be replayed. Cancellation cannot undo an external effect.</p>
      <div className="flex flex-wrap gap-2"><button type="button" disabled={!canWrite || busy || ["completed", "cancelled"].includes(selected.status)} className="rounded-md border px-3 py-2 text-sm disabled:opacity-50" onClick={() => void act("cancel")}>Cancel plan</button><button type="button" disabled={!canWrite || busy || !["running", "paused"].includes(selected.status)} className="rounded-md border px-3 py-2 text-sm disabled:opacity-50" onClick={() => void act("recover")}>Recover between steps</button></div>
      {["failed", "paused"].includes(selected.status) && <div className="space-y-2"><label className="block text-sm">Revised action plan (JSON)<textarea className="mt-1 min-h-64 w-full rounded-md border p-3 font-mono text-xs" disabled={!canWrite || busy} value={proposal} onChange={e => setProposal(e.target.value)} /></label><button type="button" disabled={!canWrite || busy} className="rounded-md border px-3 py-2 text-sm disabled:opacity-50" onClick={() => void act("replan")}>Save bounded replan</button><p className="text-xs text-neutral-500">Completed steps must stay identical. The server checks dependencies, tool bindings, revision, original deadline and remaining replan budget.</p></div>}
    </div>}
  </div>;
}
