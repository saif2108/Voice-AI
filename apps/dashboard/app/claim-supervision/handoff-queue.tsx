"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { API_BASE_URL, projectApiPath } from "../lib/api";
import { claimBase, claimRequest, watchClaim, ClaimError } from "../lib/claims";
import { resolvePendingOperation } from "../lib/claim-operation";
import { handoffStageLabel, handoffOperationKey } from "../lib/handoff-state";
import { createClaimRequestGuard } from "../lib/claim-request-guard";

type Handoff = {
  id: string; claim_id: string; attempt_id: string; request_id: string; runtime_session_id: string;
  claim_reference: string; state: string; call_state: string; source: string; revision: number;
  owner_id: string | null; error_code: string | null; can_start: boolean;
  created_at: string; expires_at: string; provider_accepted_at: string | null;
  human_joined_at: string | null; ai_yielded_at: string | null;
};
type Context = { provenance: string; claim_status: string; generated_summary: null; media: { consent: string; recording_state: string; transcript_state: string }; outstanding_tools: {tool_name: string; status: string; side_effect: string}[]; form: { progress: { completed: number; total: number; blockers: string[] }; fields: Record<string, { value: unknown; status: string }> }; history: { action: string; reason: string; actor_kind: string; at: string }[] };

export async function handoffCommand(claim: string, attempt: string, action: string, revision: number) {
  const url = `${claimBase(claim)}/call-history/${attempt}/handoff`;
  const storageKey = handoffOperationKey(projectApiPath(""), attempt, action);
  const pending = resolvePendingOperation(sessionStorage, storageKey, JSON.stringify({ action, expected_revision: revision, reason: action === "reject" ? "unavailable" : action === "release" ? "follow_up" : "operator_request" }));
  if (!pending) throw new Error("Could not prepare handoff command");
  try {
    const result = await claimRequest<Handoff>(url, { method: "POST", body: pending.body, headers: { "Idempotency-Key": pending.key } });
    sessionStorage.removeItem(storageKey);
    return result;
  } catch (error) {
    if (error instanceof ClaimError && error.status >= 400 && error.status < 500) sessionStorage.removeItem(storageKey);
    throw error;
  }
}

export function RequestHandoff({ claim, attempt, active }: { claim: string; attempt: string; active: boolean }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  return <section><button type="button" disabled={!active || busy} onClick={async () => { setBusy(true); setMessage(""); try { const result = await handoffCommand(claim, attempt, "request", 0); setMessage(`Human assistance request: ${result.state}. No immediate connection is promised.`); } catch (e) { setMessage(e instanceof Error ? e.message : "Request failed"); } finally { setBusy(false); } }}>Request human assistance</button>{!active && <p>Human assistance requires a connected call.</p>}<p role="status">{message}</p><Link className="underline" href="/claim-supervision">Open supervisor queue</Link></section>;
}

export default function HandoffQueue() {
  const [items, setItems] = useState<Handoff[] | null>(null);
  const [state, setState] = useState("");
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  const [context, setContext] = useState<Context | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const sequence = useRef(0);
  const contextRequests = useRef(createClaimRequestGuard());
  useEffect(() => { const requests = contextRequests.current; return () => requests.invalidate(); }, []);
  function clearSelection() { contextRequests.current.invalidate(); setSelected(null); setContext(null); }
  async function loadContext(item: Handoff) {
    const isCurrent = contextRequests.current.start();
    setSelected(item.id); setContext(null); setError("");
    try {
      const data = await claimRequest<Context>(`${API_BASE_URL}${projectApiPath(`/supervision/handoffs/${item.id}/context`)}`);
      if (isCurrent()) setContext(data);
    } catch (caught) { if (isCurrent()) setError(caught instanceof Error ? caught.message : "Context unavailable"); }
  }
  const refresh = useCallback(async (signal?: AbortSignal) => {
    await Promise.resolve();
    const current = ++sequence.current;
    try {
      const result = await claimRequest<Handoff[]>(`${API_BASE_URL}${projectApiPath("/supervision/handoffs")}?limit=25&offset=${offset}${state ? `&state=${state}` : ""}`, { signal });
      if (signal?.aborted || current !== sequence.current) return;
      setItems(result); setError("");
    } catch (e) { if (!signal?.aborted && current === sequence.current) { contextRequests.current.invalidate(); setItems(null); setContext(null); setError(e instanceof Error ? e.message : "Queue unavailable"); } }
  }, [offset, state]);
  useEffect(() => { const abort = new AbortController(); void Promise.resolve().then(() => refresh(abort.signal)); const timer = setInterval(() => void refresh(abort.signal), 5000); return () => { abort.abort(); clearInterval(timer); }; }, [refresh]);
  const selectedClaim = items?.find((item) => item.id === selected)?.claim_id;
  useEffect(() => {
    if (!selectedClaim) return;
    const abort = new AbortController();
    void watchClaim(`${claimBase(selectedClaim)}/events`, 0, abort.signal, () => { void refresh(abort.signal); }, () => { void refresh(abort.signal); }, false).catch(() => { /* Bounded queue polling remains visible and authoritative. */ });
    return () => abort.abort();
  }, [selectedClaim, refresh]);
  async function act(item: Handoff, action: string) {
    contextRequests.current.invalidate(); setBusy(true); setError(""); setContext(null);
    try { await handoffCommand(item.claim_id, item.attempt_id, action, item.revision); await refresh(); }
    catch (e) { await refresh(); setError(e instanceof Error ? e.message : "Handoff failed"); }
    finally { setBusy(false); }
  }
  return <section className="space-y-4 rounded border p-4"><h2 className="text-xl font-semibold">Human assistance queue</h2>
    <p>Owner/admin only. Polls persisted state every 5 seconds; selected claims also use live claim events. Operator SIP joins require approved server configuration. No real transfer is enabled by default.</p>
    <label>Handoff state <select value={state} onChange={(e) => { clearSelection(); setState(e.target.value); setOffset(0); }}><option value="">All</option>{["pending", "accepted", "preparing", "inviting", "waiting", "active", "uncertain", "releasing", "released", "rejected", "cancelled", "expired", "failed", "ended"].map((s) => <option key={s}>{s}</option>)}</select></label>{" "}<button disabled={busy} onClick={() => void refresh()}>Refresh handoffs</button>
    {items === null && !error && <p role="status">Loading human assistance requests…</p>}{error && <p role="alert">{error}</p>}{items?.length === 0 && <p>No human assistance requests.</p>}
    {items?.map((item) => <article key={item.id} className="space-y-2 rounded border p-3"><h3><Link className="underline" href={`/claim-management/${item.claim_id}`}>{item.claim_reference}</Link> — {item.state}</h3><p>{handoffStageLabel(item)}</p><p>Call: {item.call_state}. Reason: {item.source}. Revision: {item.revision}.</p><p>Attempt: {item.attempt_id}. Owner: {item.owner_id ?? "Unassigned"}.</p><p>Requested: {item.created_at}. Acceptance deadline: {item.expires_at}.</p>
      <p>Provider accepted: {item.provider_accepted_at ?? "Not confirmed"}. Human joined: {item.human_joined_at ?? "Not confirmed"}. AI yielded: {item.ai_yielded_at ?? "Not confirmed"}.</p>
      {item.error_code && <p role="status">Reconciliation required: {item.error_code}. Customer continuity is not guaranteed; inspect the call before acting.</p>}
      <div className="flex flex-wrap gap-3">{item.state === "pending" && <><button disabled={busy || item.call_state !== "connected"} onClick={() => void act(item, "accept")}>Accept request</button><button disabled={busy} onClick={() => void act(item, "reject")}>Reject — unavailable</button></>}
      {item.state === "accepted" && <><button disabled={busy || !item.can_start} onClick={() => void act(item, "start")}>Start operator join</button>{!item.can_start && <p>Only the owner can start; an approved operator destination and enabled provider are required.</p>}</>}
      {["pending", "accepted"].includes(item.state) && <button disabled={busy} onClick={() => void act(item, "cancel")}>Cancel request</button>}
      {["waiting", "active", "uncertain"].includes(item.state) && <button disabled={busy} onClick={() => void act(item, "release")}>Release operator — follow up</button>}
      {["preparing", "inviting", "waiting", "active", "uncertain", "releasing"].includes(item.state) && <button disabled={busy} onClick={() => void act(item, "reconcile")}>Reconcile provider status</button>}
      {["active", "uncertain", "released"].includes(item.state) && <button disabled={busy || item.call_state !== "connected"} onClick={() => void act(item, "end_call")}>End call through call lifecycle</button>}
      <button disabled={busy} onClick={() => void loadContext(item)}>Review handoff context</button></div>
      <p>Return to AI is unavailable. After yield, AI stays fenced; release does not restart it. Use existing call cancellation to finish the call.</p>
      {selected === item.id && context && <section><h4>Persisted claim facts — no generated summary</h4><p>Status: {context.claim_status}. Progress: {context.form.progress.completed}/{context.form.progress.total}.</p><ul>{Object.entries(context.form.fields).map(([key, field]) => <li key={key}>{key}: {JSON.stringify(field.value)} ({field.status})</li>)}</ul><p>Recording: {context.media.recording_state}; consent: {context.media.consent}; transcript: {context.media.transcript_state}.</p><h4>Outstanding tool receipts</h4>{context.outstanding_tools.length === 0 ? <p>No unsettled tool receipts recorded.</p> : <ul>{context.outstanding_tools.map((tool, index) => <li key={index}>{tool.tool_name}: {tool.status} ({tool.side_effect})</li>)}</ul>}<h4>Handoff history</h4><ol>{context.history.map((entry, index) => <li key={`${entry.at}:${index}`}>{entry.at} · {entry.actor_kind} · {entry.action} · {entry.reason}</li>)}</ol></section>}
    </article>)}
    <button disabled={offset === 0 || busy} onClick={() => { clearSelection(); setOffset(Math.max(0, offset - 25)); }}>Previous handoffs</button>{" "}<button disabled={!items || items.length < 25 || busy} onClick={() => { clearSelection(); setOffset(offset + 25); }}>Next handoffs</button>
  </section>;
}
