"use client";
import { useState } from "react";
import { projectRequest } from "../lib/api";

type Message = { id: string; role: string; status: string; parts: { payload: { text?: string } }[] };
type Feedback = { id: string; message_id: string; turn_id: string; rating: string; reason: string; actor_id: string };
export default function FeedbackInspector({sessionId, canWrite}: {sessionId: string; canWrite: boolean}) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [records, setRecords] = useState<Feedback[]>([]);
  const [messageId, setMessageId] = useState("");
  const [reason, setReason] = useState("other");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [loaded, setLoaded] = useState(false);
  const [messageOffset, setMessageOffset] = useState<number | null>(null);
  const [feedbackOffset, setFeedbackOffset] = useState<number | null>(null);
  async function load(kind = "both", offset = 0) {
    if (!sessionId || busy) return;
    setBusy(true); setError("");
    try {
      if (kind !== "feedback") {
        const data = await projectRequest<{items:Message[]; next_offset:number|null}>(`/sessions/${sessionId}/messages?limit=50&offset=${offset}`);
        setMessages(current => offset ? [...current, ...data.items] : data.items); setMessageOffset(data.next_offset);
      }
      if (kind !== "messages") {
        const data = await projectRequest<{items:Feedback[]; next_offset:number|null}>(`/sessions/${sessionId}/feedback?offset=${offset}`);
        setRecords(current => offset ? [...current, ...data.items] : data.items); setFeedbackOffset(data.next_offset);
      }
      setLoaded(true);
    } catch(e) { setError(e instanceof Error ? e.message : "Unable to load feedback."); }
    finally { setBusy(false); }
  }
  async function save(rating: string) {
    if (!canWrite || !messageId || busy) return;
    setBusy(true); setError("");
    try {
      const record = await projectRequest<Feedback>(`/sessions/${sessionId}/messages/${messageId}/feedback`, {method:"POST", body:JSON.stringify({rating,reason})});
      setRecords(current => [record, ...current.filter(item => item.id !== record.id)]);
    } catch(e) { setError(e instanceof Error ? e.message : "Unable to save feedback."); }
    finally { setBusy(false); }
  }
  return <section className="space-y-3 rounded-xl border bg-white p-5">
    <h2 className="text-lg font-semibold">Response feedback</h2>
    <p className="text-sm text-neutral-600">User ratings are saved separately from evaluations. They do not change agent policy or published versions. Saving again updates your rating for that response.</p>
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
    <button type="button" disabled={!sessionId || busy} className="rounded-md border px-3 py-2 disabled:opacity-50" onClick={() => void load()}>Load response feedback</button>
    {busy && <p role="status">Loading or saving feedback…</p>}
    {loaded && <><label className="block text-sm">Assistant response<select className="ml-2 rounded-md border p-2" disabled={busy || !canWrite} value={messageId} onChange={e => setMessageId(e.target.value)}><option value="">Choose a committed response</option>{messages.filter(m => m.role === "assistant" && m.status === "committed").map(m => <option key={m.id} value={m.id}>{m.parts.map(p => p.payload.text ?? "").join(" ").slice(0,160)} · {m.id.slice(0,8)}</option>)}</select></label>
      <label className="block text-sm">Feedback reason<select className="ml-2 rounded-md border p-2" value={reason} disabled={busy || !canWrite} onChange={e => setReason(e.target.value)}>{["other","correctness","grounding","tool","latency","language"].map(value => <option key={value}>{value}</option>)}</select></label>
      <button type="button" className="rounded-md border px-3 py-2 disabled:opacity-50" disabled={!canWrite || !messageId || busy} onClick={() => void save("helpful")}>Helpful</button>
      <button type="button" className="ml-2 rounded-md border px-3 py-2 disabled:opacity-50" disabled={!canWrite || !messageId || busy} onClick={() => void save("unhelpful")}>Unhelpful</button>
      {!canWrite && <p className="text-sm">Your role can inspect feedback but cannot submit ratings.</p>}
      {records.length === 0 && <p>No feedback saved for this session.</p>}
      <ul className="space-y-2 text-xs">{records.map(r => <li key={r.id} className="break-all">User feedback: {r.rating} · {r.reason} · response {r.message_id} · turn {r.turn_id} · actor {r.actor_id}</li>)}</ul>
      {messageOffset !== null && <button type="button" disabled={busy} onClick={() => void load("messages", messageOffset)}>Load older responses</button>}
      {feedbackOffset !== null && <button type="button" disabled={busy} onClick={() => void load("feedback", feedbackOffset)}>Load older feedback</button>}
    </>}
  </section>;
}
