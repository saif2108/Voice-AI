"use client";

import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { projectPagedRequest, projectRequest } from "../../../lib/api";
import { applyContextTokenLimits } from "../../../lib/claim-workflow";
import { useProjectWriteAccess } from "../../../lib/m3";
import PlanInspector from "../../../components/plan-inspector";
import FeedbackInspector from "../../../components/feedback-inspector";
import GroundingInspector from "../../../components/grounding-inspector";

type Version = {
  id: string; version_n: number; status: string; instructions: string; personality: string;
  locale: string; require_knowledge: boolean; llm: { provider_key: string; model: string; params?: Record<string, unknown> }; stt: unknown; tts: unknown;
  tools: unknown[]; intelligence: Record<string, unknown> | null;
};
type Session = { id: string; agent_id: string; agent_version_id: string; subject_id: string | null; identity_authority: string };
type Snapshot = {
  model_request_id: string; turn_id: string; agent_version_id: string;
  manifest: { provider_key?: string; model?: string; fallback_from_request_id?: string; fallback_reason?: string; estimator: string; estimated_input_tokens: number; output_reserve_tokens: number;
    input_limit_tokens: number | null; selections: { source: { kind: string; source_id: string; required: boolean }; selected: boolean; reason: string; estimated_tokens: number }[] };
};
const DEFAULT_CONTEXT = { context_window_tokens: 16384, max_input_tokens: 8192, output_reserve_tokens: 4096, safety_margin_percent: 20, protocol_tokens_per_message: 8, max_sources: 64 };
const DEFAULT_EXECUTION = { budget: { model_calls: 6, tool_calls: 8, input_tokens: 64000, output_tokens: 16384, tool_result_bytes: 32768, deadline_seconds: 60, estimated_cost_microunits: null }, tools: [] };
type Execution = { id: string; consumed: Record<string, number>; deadline_at: string; invocations: { invocation_id: string; tool_name: string; status: string; side_effect: string; error_category: string | null }[]; next_offset: number | null };
type ContextPolicy = typeof DEFAULT_CONTEXT;
type MemoryPolicy = { enabled: boolean; extraction_enabled: boolean; automatic_activation: boolean; scope: "session" | "subject"; retention_days: number; recall_limit: number; categories: ("preference" | "fact")[] };
const DEFAULT_MEMORY: MemoryPolicy = { enabled: false, extraction_enabled: false, automatic_activation: false, scope: "session", retention_days: 30, recall_limit: 10, categories: ["preference"] };
const LABELS: Record<keyof ContextPolicy, string> = {
  context_window_tokens: "Model context window", max_input_tokens: "Maximum input estimate",
  output_reserve_tokens: "Output token reserve", safety_margin_percent: "Estimation safety margin (%)",
  protocol_tokens_per_message: "Protocol overhead per message", max_sources: "Maximum context sources",
};

export default function IntelligencePage() {
  const { id: agentId } = useParams<{ id: string }>();
  const { canWrite, roleLoading, roleError } = useProjectWriteAccess();
  const [versions, setVersions] = useState<Version[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [context, setContext] = useState<ContextPolicy>(DEFAULT_CONTEXT);
  const [bindingMaxInputTokens, setBindingMaxInputTokens] = useState(8192);
  const [bindingMaxOutputTokens, setBindingMaxOutputTokens] = useState(4096);
  const [memory, setMemory] = useState<MemoryPolicy>(DEFAULT_MEMORY);
  const [executionJson, setExecutionJson] = useState(JSON.stringify(DEFAULT_EXECUTION, null, 2));
  const [planningMode, setPlanningMode] = useState<"direct" | "explicit">("direct");
  const [modelJson, setModelJson] = useState("{}");
  const [groundingJson, setGroundingJson] = useState('{"citations_required":false,"max_sources":5}');
  const [execution, setExecution] = useState<Execution | null>(null);
  const [executionLoading, setExecutionLoading] = useState(false);
  const [sessions, setSessions] = useState<Session[]>([]);
  const [sessionId, setSessionId] = useState("");
  const [snapshots, setSnapshots] = useState<Snapshot[]>([]);
  const [nextOffset, setNextOffset] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [inspecting, setInspecting] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const selected = versions.find(v => v.id === selectedId);
  const session = sessions.find(s => s.id === sessionId);

  const choose = useCallback((version: Version) => {
    setSelectedId(version.id);
    setModelJson(JSON.stringify(version.intelligence?.models ?? {}, null, 2));
    setContext({ ...DEFAULT_CONTEXT, ...(version.intelligence?.context as Partial<ContextPolicy> | undefined) });
    const primary = (version.intelligence?.models as { primary?: Version["llm"] } | undefined)?.primary;
    const effectiveParams = primary?.params ?? version.llm.params ?? {};
    const inputLimit = effectiveParams.max_input_tokens;
    const outputLimit = effectiveParams.max_output_tokens ?? effectiveParams.max_completion_tokens ?? effectiveParams.max_tokens;
    setBindingMaxInputTokens(typeof inputLimit === "number" && Number.isInteger(inputLimit) ? inputLimit : 8192);
    setBindingMaxOutputTokens(typeof outputLimit === "number" && Number.isInteger(outputLimit) ? outputLimit : 4096);
    setMemory({ ...DEFAULT_MEMORY, ...(version.intelligence?.memory as Partial<MemoryPolicy> | undefined) });
    setExecutionJson(JSON.stringify(version.intelligence?.execution ?? DEFAULT_EXECUTION, null, 2));
    setPlanningMode((version.intelligence?.planning as { mode?: "direct" | "explicit" } | undefined)?.mode ?? "direct");
    setGroundingJson(JSON.stringify(version.intelligence?.grounding ?? {citations_required:false, max_sources:5}, null, 2));
  }, []);
  const load = useCallback(async () => {
    setLoading(true); setError("");
    try {
      const [v, s] = await Promise.all([
        projectPagedRequest<Version>(`/agents/${agentId}/versions`),
        projectPagedRequest<Session>("/sessions"),
      ]);
      setVersions(v.items);
      const latest = [...v.items].sort((a, b) => b.version_n - a.version_n)[0];
      if (latest) choose(latest);
      setSessions(s.items.filter(item => item.agent_id === agentId));
    } catch (e) { setError(e instanceof Error ? e.message : "Unable to load intelligence configuration."); }
    finally { setLoading(false); }
  }, [agentId, choose]);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- Load authorized persisted configuration on entry.
  useEffect(() => { void load(); }, [load]);

  async function save() {
    if (!selected || !canWrite || saving) return;
    setSaving(true); setError(""); setNotice("");
    try {
      const parsedModels: unknown = JSON.parse(modelJson);
      const parsedExecution: unknown = JSON.parse(executionJson);
      const parsedGrounding: unknown = JSON.parse(groundingJson);
      if (!parsedGrounding || typeof parsedGrounding !== "object" || Array.isArray(parsedGrounding)) throw new Error("Grounding policy must be a JSON object.");
      if (!parsedExecution || typeof parsedExecution !== "object" || Array.isArray(parsedExecution)) throw new Error("Execution policy must be a JSON object.");
      if (!parsedModels || typeof parsedModels !== "object" || Array.isArray(parsedModels)) throw new Error("Model strategy must be a JSON object.");
      const tokenLimits = applyContextTokenLimits(
        selected.llm,
        parsedModels as Record<string, unknown>,
        bindingMaxInputTokens,
        bindingMaxOutputTokens,
      );
      const intelligence = { ...(selected.intelligence ?? {}), schema_version: 1, context,
        memory: { ...(selected.intelligence?.memory as Record<string, unknown> | undefined), ...memory }, execution: parsedExecution,
        planning: { ...(selected.intelligence?.planning as Record<string, unknown> | undefined), mode: planningMode }, grounding: parsedGrounding, models: tokenLimits.models };
      const body = selected.status === "draft" ? { intelligence, llm: tokenLimits.binding } : {
        instructions: selected.instructions, personality: selected.personality, locale: selected.locale,
        require_knowledge: selected.require_knowledge, llm: tokenLimits.binding, stt: selected.stt, tts: selected.tts,
        tools: selected.tools, intelligence,
      };
      const result = await projectRequest<Version>(`/agents/${agentId}/versions${selected.status === "draft" ? `/${selected.id}` : ""}`, {
        method: selected.status === "draft" ? "PATCH" : "POST", body: JSON.stringify(body),
      });
      setVersions(current => [result, ...current.filter(v => v.id !== result.id)]);
      choose(result);
      setNotice(`Saved draft v${result.version_n}. Review and publish from Versions; existing sessions keep their pinned policy.`);
    } catch (e) { setError(e instanceof Error ? e.message : "Unable to save policy."); }
    finally { setSaving(false); }
  }
  async function inspect(offset = 0) {
    if (!sessionId || inspecting) return;
    setInspecting(true); setError("");
    try {
      const result = await projectRequest<{ items: Snapshot[]; next_offset: number | null }>(`/sessions/${sessionId}/context?limit=20&offset=${offset}`);
      setSnapshots(current => offset ? [...current, ...result.items] : result.items);
      setNextOffset(result.next_offset);
    } catch (e) { setError(e instanceof Error ? e.message : "Unable to inspect context."); }
    finally { setInspecting(false); }
  }
  const inputClass = "mt-1 w-full rounded-md border border-neutral-300 bg-white px-3 py-2 text-sm disabled:opacity-50";
  async function inspectExecution(turnId: string, offset = 0) {
    if (executionLoading) return;
    setExecutionLoading(true); setError("");
    if (!offset) setExecution(null);
    try {
      const result = await projectRequest<Execution>(`/executions/${turnId}?offset=${offset}`);
      setExecution(current => offset && current?.id === result.id ? { ...result, invocations: [...current.invocations, ...result.invocations] } : result);
    } catch (e) { setError(e instanceof Error ? e.message : "Unable to inspect execution. Historical turns may have no budget record."); }
    finally { setExecutionLoading(false); }
  }
  return <section className="mx-auto max-w-5xl space-y-6 px-5 py-8">
    <header><h1 className="text-2xl font-semibold">Agent intelligence</h1><p className="mt-2 text-sm text-neutral-600">Version-pinned context limits and persisted selection evidence. Token values are conservative estimates, not billed usage.</p></header>
    {(error || roleError) && <p role="alert" className="rounded-md bg-red-50 p-3 text-red-800">{error || roleError}</p>}
    {notice && <p role="status" className="rounded-md bg-emerald-50 p-3 text-emerald-800">{notice}</p>}
    <button type="button" disabled={loading || saving} onClick={() => void load()} className="rounded-md border px-3 py-2 text-sm disabled:opacity-50">{loading ? "Loading…" : "Refresh configuration"}</button>
    {!loading && !selected && <p>Save a draft in <Link className="underline" href={`/agents/${agentId}/overview`}>Overview</Link> to configure context.</p>}
    {selected && <div className="space-y-4 rounded-xl border bg-white p-5">
      <label className="block text-sm font-medium">Version<select className={inputClass} value={selectedId} disabled={saving} onChange={e => { const v = versions.find(item => item.id === e.target.value); if (v) choose(v); }}>{versions.map(v => <option key={v.id} value={v.id}>v{v.version_n} — {v.status}</option>)}</select></label>
      {!selected.intelligence && <p className="text-sm text-neutral-600">This version uses legacy budgeting. Saving a policy opts the draft into conservative budgeting.</p>}
      <div className="grid gap-4 sm:grid-cols-2">{(Object.keys(LABELS) as (keyof ContextPolicy)[]).map(key => <label key={key} className="text-sm">{LABELS[key]}<input type="number" step="1" required className={inputClass} value={context[key]} disabled={!canWrite || saving} onChange={e => setContext(current => ({ ...current, [key]: Number(e.target.value) }))} /></label>)}</div>
      <fieldset className="grid gap-4 rounded-md border p-4 sm:grid-cols-2" disabled={!canWrite || saving}>
        <legend className="px-1 text-sm font-semibold">LLM binding token limits</legend>
        <label className="text-sm">Binding maximum input tokens<input type="number" min="128" max="64000" step="1" required className={inputClass} value={bindingMaxInputTokens} onChange={e => setBindingMaxInputTokens(Number(e.target.value))} /></label>
        <label className="text-sm">Binding maximum output tokens<input type="number" min="1" max="8192" step="1" required className={inputClass} value={bindingMaxOutputTokens} onChange={e => setBindingMaxOutputTokens(Number(e.target.value))} /></label>
        <p className="text-xs text-neutral-600 sm:col-span-2">Saved to both the version LLM binding and any intelligence primary-model override. The effective input limit is the smallest of the binding limit, policy maximum input, and context window minus the output reserve.</p>
      </fieldset>
      <p className="text-xs text-neutral-600">Required knowledge and complete tool exchanges cannot be silently dropped. Published versions are immutable.</p>
      <p className="text-xs text-neutral-600">Effective output reserve is the larger of this policy reserve and the model output limit.</p>
      <fieldset className="space-y-3 rounded-md border p-4" disabled={!canWrite || saving}>
        <legend className="px-1 text-sm font-semibold">Persistent memory recall</legend>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={memory.enabled} onChange={e => setMemory(current => ({ ...current, enabled: e.target.checked, extraction_enabled: e.target.checked && current.extraction_enabled }))} />Enable memory recall for this version</label>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" disabled={!memory.enabled} checked={memory.extraction_enabled} onChange={e => setMemory(current => ({ ...current, extraction_enabled: e.target.checked }))} />Extract supported preferences/name statements after committed turns</label>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" disabled={!memory.extraction_enabled} checked={memory.automatic_activation} onChange={e => setMemory(current => ({ ...current, automatic_activation: e.target.checked }))} />Automatically activate verbatim “I prefer” statements</label>
        <label className="block text-sm">Recall scope<select className={inputClass} value={memory.scope} onChange={e => setMemory(current => ({ ...current, scope: e.target.value as MemoryPolicy["scope"] }))}><option value="session">This session only</option><option value="subject">Verified caller across sessions</option></select></label>
        <div className="flex flex-wrap gap-4">{(["preference", "fact"] as const).map(category => <label key={category} className="flex items-center gap-2 text-sm"><input type="checkbox" checked={memory.categories.includes(category)} disabled={memory.categories.length === 1 && memory.categories.includes(category)} onChange={e => setMemory(current => ({ ...current, categories: e.target.checked ? [...current.categories, category] : current.categories.filter(value => value !== category) }))} />Recall {category === "preference" ? "preferences" : "facts"}</label>)}</div>
        <p className="text-xs text-neutral-500">At least one category must remain selected.</p>
        <div className="grid gap-3 sm:grid-cols-2"><label className="text-sm">Default retention (days)<input className={inputClass} type="number" min="1" max="3650" value={memory.retention_days} onChange={e => setMemory(current => ({ ...current, retention_days: Number(e.target.value) }))} /></label><label className="text-sm">Recall limit<input className={inputClass} type="number" min="1" max="20" value={memory.recall_limit} onChange={e => setMemory(current => ({ ...current, recall_limit: Number(e.target.value) }))} /></label></div>
        <p className="text-xs text-neutral-500">Anonymous callers remain session scoped. Extraction needs the background worker. Only bounded, verbatim first-person statements are accepted; inferred items are candidates by default. Sensitive data and instruction-like text are rejected.</p>
        <Link className="text-sm underline" href={`/agents/${agentId}/memory`}>Manage explicit memories</Link>
      </fieldset>
      <fieldset className="space-y-3 rounded-md border p-4" disabled={!canWrite || saving}>
        <legend className="px-1 text-sm font-semibold">Execution limits and tool permissions</legend>
        <label className="block text-sm">Planning mode<select className={inputClass} value={planningMode} onChange={e => setPlanningMode(e.target.value as "direct" | "explicit")}><option value="direct">Direct</option><option value="explicit">Explicit /plan tasks</option></select></label>
        <label className="block text-sm">Execution policy (JSON)<textarea className={`${inputClass} min-h-64 font-mono`} value={executionJson} onChange={e => setExecutionJson(e.target.value)} spellCheck={false} /></label>
        <label className="block text-sm">Model strategy (JSON)<textarea className={`${inputClass} min-h-32 font-mono`} value={modelJson} onChange={e => setModelJson(e.target.value)} spellCheck={false} /></label>
        <p className="text-xs text-neutral-600">Optional primary, summary, extraction and one fallback binding use provider_key, model and params. Primary defaults to the version LLM. Fallback is limited to a rejected first model request before output or actions, with the original budget/deadline. Strict structured output is unsupported by the streaming adapters. Account access and verified capabilities are checked before publication.</p>
        <label className="block text-sm">Grounding policy (JSON)<textarea className={`${inputClass} min-h-32 font-mono`} value={groundingJson} onChange={e => setGroundingJson(e.target.value)} spellCheck={false} /></label>
        <p className="text-xs text-neutral-600">citations_required rejects final answers without a valid source reference. max_sources bounds retrieval. Optional filters.document_ids and filters.knowledge_base_ids contain UUID lists; they can only narrow the published knowledge scope.</p>
        <p className="text-xs text-neutral-600">Limits apply across model calls, tools, and resumed workflow steps. Token counts are estimates. External tools need an explicit named permission; write methods require write risk. Approval-required actions are refused because an approval service is unavailable. Cost limits are unavailable without validated pricing; leave estimated_cost_microunits null.</p>
      </fieldset>
      <button type="button" onClick={() => void save()} disabled={!canWrite || roleLoading || saving} className="rounded-md bg-neutral-950 px-4 py-2 text-sm text-white disabled:opacity-50">{saving ? "Saving…" : selected.status === "draft" ? "Save intelligence policy" : "Create draft with this policy"}</button>
      {!roleLoading && !canWrite && <p className="text-sm text-neutral-500">Your project role allows inspection only.</p>}
      <Link className="ml-4 text-sm underline" href={`/agents/${agentId}/versions`}>Review and publish</Link>
    </div>}
    <div className="space-y-4 rounded-xl border bg-white p-5">
      <h2 className="text-lg font-semibold">Session context inspection</h2>
      <label className="block text-sm">Session<select className={inputClass} value={sessionId} disabled={inspecting} onChange={e => { setSessionId(e.target.value); setSnapshots([]); setNextOffset(null); setExecution(null); }}><option value="">Select a session</option>{sessions.map(s => <option key={s.id} value={s.id}>{s.id}</option>)}</select></label>
      {session && <p className="break-all text-xs text-neutral-500">Pinned version: {session.agent_version_id} · Identity: {session.identity_authority} · Subject: {session.subject_id ?? "session only"}</p>}
      <button type="button" disabled={!sessionId || inspecting} onClick={() => void inspect()} className="rounded-md border px-3 py-2 text-sm disabled:opacity-50">{inspecting ? "Loading evidence…" : "Load context evidence"}</button>
      {sessionId && !inspecting && snapshots.length === 0 && <p className="text-sm text-neutral-500">No context evidence loaded. New model requests record evidence; historical requests are not backfilled.</p>}
      {snapshots.map(snapshot => <details key={snapshot.model_request_id} className="rounded-md border p-3"><summary className="cursor-pointer break-all text-sm">Request {snapshot.model_request_id} · Input estimate {snapshot.manifest.estimated_input_tokens} / {snapshot.manifest.input_limit_tokens ?? "unbounded"} · Output reserve {snapshot.manifest.output_reserve_tokens}</summary><p className="mt-2 break-all text-xs text-neutral-500">Model: {snapshot.manifest.provider_key ?? "historical unknown"} / {snapshot.manifest.model ?? "historical unknown"}{snapshot.manifest.fallback_reason && ` · Fallback: ${snapshot.manifest.fallback_reason} from ${snapshot.manifest.fallback_from_request_id}`} · Turn: {snapshot.turn_id} · Estimator: {snapshot.manifest.estimator}</p><div className="mt-3 overflow-x-auto"><table className="w-full text-left text-xs"><thead><tr><th className="p-2">Source</th><th className="p-2">Selection</th><th className="p-2">Estimate</th></tr></thead><tbody>{snapshot.manifest.selections.map((item, index) => <tr key={index} className="border-t"><td className="break-all p-2">{item.source.kind}: {item.source.source_id}{item.source.required && " (required)"}</td><td className="p-2">{item.selected ? "Included" : "Omitted"} · {item.reason}</td><td className="p-2">{item.estimated_tokens}</td></tr>)}</tbody></table></div></details>)}
      {nextOffset !== null && <button type="button" disabled={inspecting} className="rounded-md border px-3 py-2 text-sm" onClick={() => void inspect(nextOffset)}>Load older requests</button>}
      {snapshots.length > 0 && <div className="flex flex-wrap gap-2">{[...new Set(snapshots.map(snapshot => snapshot.turn_id))].map(turnId => <button type="button" key={turnId} disabled={executionLoading} className="rounded-md border px-3 py-2 text-xs disabled:opacity-50" onClick={() => void inspectExecution(turnId)}>Inspect execution {turnId}</button>)}</div>}
      {executionLoading && <p role="status">Loading execution evidence...</p>}
      {execution && <div className="space-y-2 rounded-md border p-3"><h3 className="break-all text-sm font-semibold">Execution {execution.id}</h3><p className="text-xs">Deadline: {execution.deadline_at}</p><pre className="overflow-x-auto text-xs">{JSON.stringify(execution.consumed, null, 2)}</pre><ul className="space-y-2 text-xs">{execution.invocations.map(item => <li key={item.invocation_id}>{item.tool_name} / {item.invocation_id}: {item.status} (effect: {item.side_effect}){item.error_category && ` / ${item.error_category}`}</li>)}</ul><p className="text-xs text-neutral-500">Uncertain invocations are not automatically replayed. Inputs and result content are omitted from this inspection.</p>{execution.next_offset !== null && <button type="button" disabled={executionLoading} className="rounded-md border px-3 py-2 text-xs" onClick={() => void inspectExecution(execution.id, execution.next_offset!)}>Load more invocations</button>}</div>}
    </div>
    <PlanInspector sessionId={sessionId} canWrite={canWrite} />
    <GroundingInspector sessionId={sessionId} />
    <FeedbackInspector key={sessionId} sessionId={sessionId} canWrite={canWrite} />
  </section>;
}
