"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { API_BASE_URL, pagedItems, projectApiPath } from "../../lib/api";
import { ClaimError, claimBase, claimRequest, type Snapshot } from "../../lib/claims";
import { clearPendingOperation, memoryOperationStorage, resolvePendingOperation } from "../../lib/claim-operation";
import { callCanCancel, callCanReschedule, claimCallBody, claimCallVersionEligible, callStateDetail, effectiveClaimModel, maskedClaimRecipient, scheduledInstant, statusLabel, type CallRequest, type ClaimAgentConfig } from "../../lib/claim-workflow";

type Version = ClaimAgentConfig & { id: string; status: string; version_n: number };
const inputStyle = "mt-1 min-h-11 w-full rounded-md border border-neutral-300 bg-white px-3 py-2 text-sm";
const buttonStyle = "min-h-10 rounded-md border px-3 py-2 text-sm font-medium disabled:opacity-40";

export default function CallRequests({ claimId, snapshot }: { claimId: string; snapshot: Snapshot | null }) {
  const [calls, setCalls] = useState<CallRequest[]>([]);
  const [agents, setAgents] = useState<Array<{ id: string; name: string }>>([]);
  const [agentId, setAgentId] = useState("");
  const [versions, setVersions] = useState<Version[]>([]);
  const [versionId, setVersionId] = useState("");
  const [mode, setMode] = useState("immediate");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [choosingVersions, setChoosingVersions] = useState(false);
  const [configurationRetry, setConfigurationRetry] = useState(0);
  const [rescheduleId, setRescheduleId] = useState<string | null>(null);
  const pending = useRef(memoryOperationStorage());
  const submitting = useRef(false);
  const loadSequence = useRef(0);
  const mounted = useRef(true);
  const mutation = useRef<AbortController | null>(null);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; loadSequence.current += 1; mutation.current?.abort(); }; }, [claimId]);
  const canWrite = snapshot?.permissions?.can_edit === true;
  const load = useCallback(async (signal?: AbortSignal) => {
    await Promise.resolve();
    if (signal?.aborted) return;
    const request = ++loadSequence.current;
    try {
      const result = await claimRequest<CallRequest[]>(claimBase(claimId) + "/calls?limit=100", { signal });
      if (!signal?.aborted && mounted.current && request === loadSequence.current) { setCalls(result); setLoading(false); }
    } catch (caught) { if (!signal?.aborted && mounted.current && request === loadSequence.current) { setError(caught instanceof Error ? caught.message : "Unable to load call requests"); setLoading(false); } }
  }, [claimId]);
  useEffect(() => { const controller = new AbortController(); void Promise.resolve().then(() => load(controller.signal)); return () => controller.abort(); }, [load, snapshot?.watermark]);
  useEffect(() => {
    if (!canWrite) return;
    let stopped = false;
    void Promise.resolve().then(() => pagedItems<{ id: string; name: string }>(`${API_BASE_URL}${projectApiPath("/agents")}`))
      .then((result) => { if (!stopped) setAgents(result); }).catch((caught: Error) => { if (!stopped) setError(caught.message); });
    return () => { stopped = true; };
  }, [canWrite, configurationRetry]);
  useEffect(() => {
    if (!agentId) return;
    let stopped = false;
    void Promise.resolve().then(() => pagedItems<Version>(`${API_BASE_URL}${projectApiPath(`/agents/${agentId}/versions`)}`))
      .then((result) => { if (!stopped) { setVersions(result.filter(claimCallVersionEligible)); setChoosingVersions(false); } })
      .catch((caught: Error) => { if (!stopped) { setError(caught.message); setChoosingVersions(false); } });
    return () => { stopped = true; };
  }, [agentId, configurationRetry]);

  async function command(key: string, path: string, body: object) {
    if (!canWrite || submitting.current) return;
    submitting.current = true; setBusy(true); setError(""); setNotice("");
    const abort = new AbortController(); mutation.current = abort;
    try {
      const operation = resolvePendingOperation(pending.current, key, JSON.stringify(body))!;
      const result = await claimRequest<CallRequest>(claimBase(claimId) + path, { method: "POST", headers: { "Idempotency-Key": operation.key }, body: operation.body, signal: abort.signal });
      clearPendingOperation(pending.current, key);
      if (!mounted.current || abort.signal.aborted) return;
      loadSequence.current += 1;
      setCalls((old) => [result, ...old.filter((call) => call.call_request_id !== result.call_request_id)]);
      setNotice(`Server reports: ${statusLabel(result.state)}. ${callStateDetail(result.state)}`);
      setRescheduleId(null);
    } catch (caught) {
      if (caught instanceof ClaimError && caught.status < 500 && caught.code !== "call_idempotency_conflict") clearPendingOperation(pending.current, key);
      if (mounted.current && !abort.signal.aborted) setError(caught instanceof Error ? caught.message : "Call request failed");
    } finally {
      if (mounted.current && !abort.signal.aborted) { await load(abort.signal); setBusy(false); }
      mutation.current = null;
      submitting.current = false;
    }
  }

  function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!snapshot || !canWrite || busy) return;
    const data = new FormData(event.currentTarget);
    try {
      const schedule = mode === "scheduled" ? scheduledInstant(String(data.get("schedule")), Intl.DateTimeFormat().resolvedOptions().timeZone) : undefined;
      const body = claimCallBody(versions.find((item) => item.id === versionId), snapshot.claim.revision, String(data.get("consent") ?? ""), String(data.get("reason") ?? ""), data.get("authorized") === "on", schedule);
      void command("create", "/calls", body);
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Invalid call request"); }
  }
  const hasActiveCall = calls.some((call) => callCanCancel(call) || call.cancellation_requested && !["completed", "busy", "no_answer", "failed", "cancelled"].includes(call.state));
  const version = versions.find((item) => item.id === versionId);
  const claimTool = version && claimCallVersionEligible(version);
  return <section className="mx-auto max-w-4xl space-y-4 p-4 sm:p-6" aria-labelledby="call-requests-heading">
    <h2 id="call-requests-heading" className="text-xl font-semibold">Call requests</h2>
    <p className="text-sm text-neutral-600">Calls use the registered contact number. A published claims agent, contact consent and operator-enabled telephony are required. Automatic retries are disabled.</p>
    {maskedClaimRecipient(snapshot?.claim.contact_phone) && <p className="text-sm">Registered recipient: {maskedClaimRecipient(snapshot?.claim.contact_phone)}</p>}
    <p className="rounded border p-3 text-sm">Automatic agent routing is not available from this service. Select a published claims version; the backend handles preparation and call execution after your authorized request.</p>
    {error && <p role="alert" className="rounded-md border border-red-200 p-3 text-sm text-red-700">{error} After a network/server failure, retry uses the original request. If you reload, inspect request history before creating another call.</p>}{notice && <p role="status" className="rounded-md bg-neutral-50 p-3 text-sm">{notice}</p>}
    {canWrite && <form onSubmit={create} className="space-y-4 rounded-xl border border-neutral-200 p-4">
      <h3 className="font-medium">Request a call</h3><div className="flex flex-wrap gap-3"><Link href="/agents" className="text-sm underline">Configure or publish an agent</Link><button type="button" disabled={busy} className="text-sm underline disabled:opacity-40" onClick={() => { setError(""); setVersions([]); setVersionId(""); setChoosingVersions(!!agentId); setConfigurationRetry((value) => value + 1); }}>Reload agent choices</button></div>
      <fieldset disabled={busy || loading || hasActiveCall} className="grid gap-4 sm:grid-cols-2 disabled:opacity-50">
        <label className="text-sm">Agent<select required className={inputStyle} value={agentId} onChange={(event) => { setAgentId(event.target.value); setVersions([]); setVersionId(""); setChoosingVersions(!!event.target.value); }}><option value="">Choose an agent</option>{agents.map((agent) => <option key={agent.id} value={agent.id}>{agent.name}</option>)}</select></label>
        <label className="text-sm">Published version<select required disabled={choosingVersions || !agentId} className={inputStyle} value={versionId} onChange={(event) => setVersionId(event.target.value)}><option value="">{choosingVersions ? "Loading versions…" : "Choose a published version"}</option>{versions.map((item) => <option key={item.id} value={item.id}>Version {item.version_n} · {effectiveClaimModel(item)?.provider_key}/{effectiveClaimModel(item)?.model}</option>)}</select></label>
        <label className="text-sm">When<select className={inputStyle} value={mode} onChange={(event) => setMode(event.target.value)}><option value="immediate">As soon as eligible</option><option value="scheduled">Future local time</option></select></label>
        {mode === "scheduled" && <label className="text-sm">Local date/time<input className={inputStyle} type="datetime-local" name="schedule" required /></label>}
        <label className="text-sm">Contact-consent reference<input name="consent" pattern="[A-Za-z0-9_.:-]+" maxLength={128} required className={inputStyle} /></label>
        <label className="text-sm">Reason<input name="reason" maxLength={200} required className={inputStyle} /></label>
        <label className="flex items-start gap-2 text-sm sm:col-span-2"><input name="authorized" type="checkbox" required className="mt-1" /> I am authorized to request this telephone call and have recorded the customer’s contact consent.</label>
      </fieldset>
      {agentId && !choosingVersions && versions.length === 0 && <p role="status" className="text-sm text-amber-800">No eligible published versions were loaded. Check any loading error above, or enable the claims tool in a draft and publish it.</p>}
      {hasActiveCall && <p className="text-sm">An existing call request is still open. Review it before requesting another call.</p>}
      <button className={buttonStyle} disabled={busy || loading || hasActiveCall || !versionId || !claimTool}>{busy ? "Submitting…" : "Request authorized call"}</button>
    </form>}
    {!canWrite && snapshot && <p className="text-sm text-neutral-600">This claim or your role does not permit new call requests.</p>}
    <button type="button" className={buttonStyle} disabled={busy} onClick={() => { setError(""); void load(); }}>Refresh requests</button>
    {loading && <p role="status">Loading call requests…</p>}{!loading && calls.length === 0 && <p className="text-sm">No call requests yet.</p>}
    <ul className="space-y-3">{calls.map((call) => <li key={call.call_request_id} className="space-y-3 rounded-xl border p-4 text-sm"><p className="font-medium">{statusLabel(call.state)} · {call.attempt_count} attempt(s)</p><p>{callStateDetail(call.state)}</p><p>{new Date(call.scheduled_at).toLocaleString()} · {call.timezone}</p><p className="break-all text-xs text-neutral-500">Published agent version {call.agent_version_id} · Request {call.call_request_id}</p>{call.failure_code && <p role="status">{call.failure_code}</p>}{call.cancellation_requested && <p>Cancellation requested; wait for server reconciliation.</p>}
      {canWrite && <div className="flex flex-wrap gap-3">{callCanCancel(call) && <button className={buttonStyle} disabled={busy} onClick={() => { if (window.confirm("Request cancellation of this call? A connected leg may take time to end.")) void command(`cancel:${call.call_request_id}`, `/calls/${call.call_request_id}/cancel`, { expected_revision: call.revision, reason: "Operator requested cancellation" }); }}>Cancel call request</button>}{callCanReschedule(call) && <button className={buttonStyle} disabled={busy} onClick={() => setRescheduleId(rescheduleId === call.call_request_id ? null : call.call_request_id)}>Reschedule</button>}</div>}
      {canWrite && rescheduleId === call.call_request_id && <form className="flex flex-col gap-3 sm:flex-row sm:items-end" onSubmit={(event) => { event.preventDefault(); try { const data = new FormData(event.currentTarget); const schedule = scheduledInstant(String(data.get("date")), Intl.DateTimeFormat().resolvedOptions().timeZone); void command(`reschedule:${call.call_request_id}`, `/calls/${call.call_request_id}/reschedule`, { expected_revision: call.revision, reason: "Operator requested reschedule", ...schedule }); } catch (caught) { setError(caught instanceof Error ? caught.message : "Invalid date"); } }}><label>New local date/time<input type="datetime-local" name="date" required disabled={busy} className={inputStyle} /></label><button disabled={busy} className={buttonStyle}>Save schedule</button></form>}
    </li>)}</ul>
  </section>;
}
