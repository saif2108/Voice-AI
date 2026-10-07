"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { FormEvent, useCallback, useEffect, useState } from "react";
import { projectPagedRequest, projectRequest } from "../../../lib/api";
import { useProjectWriteAccess } from "../../../lib/m3";

type Memory = { id: string; key: string; content: string | null; scope: string; subject_id: string | null; session_id: string | null; category: string; origin: string; status: string; revision: number; expires_at: string };
type Session = { id: string; agent_id: string; created_by: string | null; subject_id: string | null };
type Detail = { item: Memory; revisions: { id: string; revision: number; content: string | null; origin: string }[]; sources: { revision_id: string; kind: string; message_id: string | null }[]; next_revision_offset: number | null };

export default function MemoryPage() {
  const { id: agentId } = useParams<{ id: string }>();
  const { canWrite, roleLoading, roleError } = useProjectWriteAccess();
  const [items, setItems] = useState<Memory[]>([]);
  const [sessions, setSessions] = useState<Session[]>([]);
  const [sessionId, setSessionId] = useState("");
  const [scope, setScope] = useState("session");
  const [category, setCategory] = useState("preference");
  const [key, setKey] = useState("");
  const [content, setContent] = useState("");
  const [expires, setExpires] = useState("");
  const [detail, setDetail] = useState<Detail | null>(null);
  const [correction, setCorrection] = useState("");
  const [correctionExpires, setCorrectionExpires] = useState("");
  const [forgetConfirm, setForgetConfirm] = useState(false);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const path = `/agents/${agentId}/memories`;
  const inputClass = "mt-1 w-full rounded-md border border-neutral-300 bg-white px-3 py-2 text-sm disabled:opacity-50";
  const load = useCallback(async () => {
    setLoading(true); setError("");
    try {
      const [memories, available] = await Promise.all([projectPagedRequest<Memory>(path), projectPagedRequest<Session>("/sessions")]);
      setItems(memories.items);
      setSessions(available.items.filter(s => s.agent_id === agentId && s.created_by === localStorage.getItem("xymphony_user_id")));
    } catch (e) { setError(e instanceof Error ? e.message : "Unable to load memory."); }
    finally { setLoading(false); }
  }, [agentId, path]);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- Load authorized persisted memory on entry.
  useEffect(() => { void load(); }, [load]);
  async function inspect(id: string, offset = 0) {
    setBusy(true); setError(""); setForgetConfirm(false);
    try {
      const result = await projectRequest<Detail>(`${path}/${id}?revision_offset=${offset}`);
      setDetail(current => offset && current ? { ...result, revisions: [...current.revisions, ...result.revisions], sources: [...current.sources, ...result.sources] } : result); if (!offset) { setCorrection(result.item.content ?? ""); setCorrectionExpires(""); }
    } catch (e) { setError(e instanceof Error ? e.message : "Unable to inspect memory."); }
    finally { setBusy(false); }
  }
  async function create(event: FormEvent) {
    event.preventDefault(); if (!canWrite || busy) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await projectRequest<Memory>(path, { method: "POST", body: JSON.stringify({ session_id: sessionId, scope, category, key, content, ...(expires ? { expires_at: new Date(expires).toISOString() } : {}) }) });
      setItems(current => [result, ...current]); setKey(""); setContent(""); setExpires("");
      setNotice("Explicit memory saved. Recall follows the session's published memory policy.");
    } catch (e) { setError(e instanceof Error ? e.message : "Unable to create memory."); }
    finally { setBusy(false); }
  }
  async function mutate(action: "correct" | "activate" | "reject" | "supersede" | "forget") {
    if (!detail || !canWrite || busy) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await projectRequest<Memory>(`${path}/${detail.item.id}${action === "correct" ? "" : "/transition"}`, {
        method: action === "correct" ? "PATCH" : "POST", body: JSON.stringify({ expected_revision: detail.item.revision, ...(action === "correct" ? { content: correction, ...(correctionExpires ? { expires_at: new Date(correctionExpires).toISOString() } : {}) } : { action }) }),
      });
      setItems(current => current.map(item => item.id === result.id ? result : item));
      setDetail(null); setCorrection(""); setForgetConfirm(false);
      setNotice(action === "forget" ? "Memory forgotten. Stored revision content was removed and the tombstone prevents resurrection." : `Memory ${action === "correct" ? "corrected" : result.status}.`);
    } catch (e) { setError(e instanceof Error ? e.message : "Unable to change memory. Refresh to check its current revision."); }
    finally { setBusy(false); }
  }
  return <section className="mx-auto max-w-5xl space-y-6 px-5 py-8">
    <header><h1 className="text-2xl font-semibold">Agent memory</h1><p className="mt-2 text-sm text-neutral-600">Your memories are scoped to this agent and a session or verified caller. Other project members cannot read your private memories.</p><Link className="mt-2 inline-block text-sm underline" href={`/agents/${agentId}/intelligence`}>Configure published memory policy</Link></header>
    {(error || roleError) && <p role="alert" className="rounded-md bg-red-50 p-3 text-red-800">{error || roleError}</p>}
    {notice && <p role="status" className="rounded-md bg-emerald-50 p-3 text-emerald-800">{notice}</p>}
    <button type="button" disabled={loading || busy} onClick={() => { setDetail(null); void load(); }} className="rounded-md border px-3 py-2 text-sm disabled:opacity-50">{loading ? "LoadingÃƒÂ¢Ã¢â€šÂ¬Ã‚Â¦" : "Refresh memory"}</button>
    <form onSubmit={create} className="space-y-4 rounded-xl border bg-white p-5">
      <h2 className="text-lg font-semibold">Remember an explicit preference or fact</h2>
      <fieldset className="space-y-4" disabled={!canWrite || busy || roleLoading}>
        <label className="block text-sm">Source session<select required className={inputClass} value={sessionId} onChange={e => setSessionId(e.target.value)}><option value="">Choose your session</option>{sessions.map(s => <option key={s.id} value={s.id}>{s.id}{!s.subject_id && " (session only)"}</option>)}</select></label>
        <div className="grid gap-4 sm:grid-cols-2"><label className="text-sm">Memory scope<select className={inputClass} value={scope} onChange={e => setScope(e.target.value)}><option value="session">This session only</option><option value="subject">Verified caller across sessions</option></select></label><label className="text-sm">Category<select className={inputClass} value={category} onChange={e => setCategory(e.target.value)}><option value="preference">Preference</option><option value="fact">Fact</option></select></label></div>
        <label className="block text-sm">Normalized key<input className={inputClass} required pattern="[a-z][a-z0-9_.\-]{0,127}" maxLength={128} placeholder="answer.style" value={key} onChange={e => setKey(e.target.value)} /></label>
        <label className="block text-sm">Memory content<textarea className={inputClass} required maxLength={2000} rows={3} value={content} onChange={e => setContent(e.target.value)} /></label>
        <label className="block text-sm">Expires at (optional; local time)<input className={inputClass} type="datetime-local" value={expires} onChange={e => setExpires(e.target.value)} /></label>
        <button type="submit" className="rounded-md bg-neutral-950 px-4 py-2 text-sm text-white disabled:opacity-50" disabled={!sessionId || busy}>Save explicit memory</button>
      </fieldset>
      {!canWrite && !roleLoading && <p className="text-sm text-neutral-500">Your role allows inspection only.</p>}
      <p className="text-xs text-neutral-500">Explicit memories can be managed while recall is disabled. Published versions control whether, where, and which categories are recalled. Extraction is not yet available.</p>
    </form>
    <div className="space-y-3"><h2 className="text-lg font-semibold">Stored memories</h2>{!loading && items.length === 0 && <p className="text-sm text-neutral-500">No memories in your scope.</p>}{items.map(item => <button type="button" key={item.id} disabled={busy} onClick={() => void inspect(item.id)} className="block w-full rounded-lg border bg-white p-4 text-left disabled:opacity-50"><span className="font-medium">{item.key}</span><span className="ml-3 text-xs text-neutral-500">{item.status} Ãƒâ€šÃ‚Â· {item.origin} Ãƒâ€šÃ‚Â· {item.scope} Ãƒâ€šÃ‚Â· revision {item.revision}</span><span className="mt-2 block text-sm">{item.content ?? "Content removed"}</span><span className="mt-1 block text-xs text-neutral-500">Expires {new Date(item.expires_at).toLocaleString()}</span></button>)}</div>
    {detail && <section className="space-y-4 rounded-xl border bg-white p-5" aria-label="Memory details"><h2 className="text-lg font-semibold">{detail.item.key}</h2><p className="break-all text-xs text-neutral-500">{detail.item.status} Ãƒâ€šÃ‚Â· {detail.item.scope}: {detail.item.subject_id ?? detail.item.session_id} Ãƒâ€šÃ‚Â· {detail.item.origin}</p><h3 className="text-sm font-semibold">Provenance and revisions</h3>{detail.revisions.map(r => <div key={r.id} className="rounded-md bg-neutral-50 p-3 text-sm"><p>Revision {r.revision} Ãƒâ€šÃ‚Â· {r.origin}</p><p>{r.content ?? "Content removed"}</p>{detail.sources.filter(s => s.revision_id === r.id).map((s, i) => <p className="break-all text-xs text-neutral-500" key={i}>Source: {s.kind}{s.message_id ? ` Ãƒâ€šÃ‚Â· message ${s.message_id}` : " Ãƒâ€šÃ‚Â· explicit user entry"}</p>)}</div>)}
      {detail.next_revision_offset != null && <button type="button" disabled={busy} className="rounded-md border px-3 py-2 text-sm" onClick={() => void inspect(detail.item.id, detail.next_revision_offset ?? 0)}>Load older revisions</button>}
      {detail.item.status !== "forgotten" && <fieldset className="space-y-3" disabled={!canWrite || busy}><label className="block text-sm">Correction<textarea className={inputClass} maxLength={2000} rows={3} value={correction} onChange={e => setCorrection(e.target.value)} /></label><label className="block text-sm">New expiration (optional; local time)<input type="datetime-local" className={inputClass} value={correctionExpires} onChange={e => setCorrectionExpires(e.target.value)} /></label><div className="flex flex-wrap gap-2"><button type="button" disabled={!correction.trim()} className="rounded-md border px-3 py-2 text-sm" onClick={() => void mutate("correct")}>Save correction</button>{["candidate", "conflicted"].includes(detail.item.status) && <><button type="button" className="rounded-md border px-3 py-2 text-sm" onClick={() => void mutate("activate")}>Activate</button><button type="button" className="rounded-md border px-3 py-2 text-sm" onClick={() => void mutate("reject")}>Reject</button></>}{detail.item.status === "active" && <button type="button" className="rounded-md border px-3 py-2 text-sm" onClick={() => void mutate("supersede")}>Supersede</button>}<button type="button" className="rounded-md border border-red-300 px-3 py-2 text-sm text-red-700" onClick={() => setForgetConfirm(true)}>Forget memory</button></div>{forgetConfirm && <div className="rounded-md bg-red-50 p-3 text-sm text-red-800"><p>Forgetting removes stored memory revision content and provenance links. A minimal tombstone remains. Original conversation messages are retained by their separate session retention policy.</p><button type="button" className="mt-2 rounded-md border border-red-400 px-3 py-2" onClick={() => void mutate("forget")}>Confirm forgetting</button><button type="button" className="ml-2 underline" onClick={() => setForgetConfirm(false)}>Cancel</button></div>}</fieldset>}
    </section>}
  </section>;
}
