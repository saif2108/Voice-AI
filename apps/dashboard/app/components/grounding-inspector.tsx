"use client";

import { useEffect, useRef, useState } from "react";
import { projectRequest } from "../lib/api";

type Source = { chunk_id: string; document_id: string; generation_id: string; start: number; end: number };
type Evidence = { request_id: string; turn_id: string; manifest: { sources: Source[]; citations: { source_id: string; answer_start: number; answer_end: number }[]; answer_sha256: string | null } };
export default function GroundingInspector({ sessionId }: { sessionId: string }) {
  const [items, setItems] = useState<Evidence[]>([]);
  const [next, setNext] = useState<number | null>(null);
  const [passage, setPassage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const generation = useRef(0);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- Session changes must clear prior session evidence.
  useEffect(() => {generation.current += 1; setItems([]); setNext(null); setPassage(""); setError(""); setLoaded(false);}, [sessionId]);
  async function load(offset = 0) {
    if (!sessionId || busy) return;
    const requested = generation.current; setBusy(true); setError("");
    try {
      const data = await projectRequest<{items: Evidence[]; next_offset: number | null}>(`/sessions/${sessionId}/grounding?offset=${offset}`);
      if (requested !== generation.current) return;
      setItems(current => offset ? [...current, ...data.items] : data.items); setNext(data.next_offset); setLoaded(true);
    } catch(e) {if (requested === generation.current) setError(e instanceof Error ? e.message : "Unable to load grounding.");}
    finally {setBusy(false);}
  }
  async function inspect(request: string, source: string) {
    if (busy) return;
    const requested = generation.current; setBusy(true); setError(""); setPassage("");
    try {
      const data = await projectRequest<{content: string}>(`/grounding/${request}/sources/${source}`);
      if (requested === generation.current) setPassage(data.content);
    } catch(e) {if (requested === generation.current) setError(e instanceof Error ? e.message : "Unable to resolve source.");}
    finally {setBusy(false);}
  }
  return <section className="space-y-3 rounded-xl border bg-white p-5"><h2 className="text-lg font-semibold">Grounding and citations</h2><p className="text-sm text-neutral-600">These passages were selected for real model requests. Valid references prove accessible source identity, not that every generated claim is correct.</p>{error && <p role="alert" className="text-sm text-red-700">{error}</p>}<button type="button" disabled={!sessionId || busy} className="rounded-md border px-3 py-2 text-sm disabled:opacity-50" onClick={() => void load()}>Load grounding evidence</button>{busy && <p role="status" className="text-sm">Loading grounding…</p>}{loaded && items.length === 0 && <p className="text-sm text-neutral-500">No grounding evidence in this session. Historical requests are not backfilled.</p>}{items.map(item => <div key={item.request_id} className="space-y-2 rounded-md border p-3 text-xs"><p className="break-all">Request: {item.request_id} · Turn: {item.turn_id} · Valid citations: {item.manifest.citations.length}</p>{item.manifest.sources.map(source => <button type="button" key={source.chunk_id} disabled={busy} className="block break-all text-left underline" onClick={() => void inspect(item.request_id, source.chunk_id)}>Inspect passage {source.chunk_id} · generation {source.generation_id}</button>)}</div>)}{next !== null && <button type="button" disabled={busy} className="rounded-md border px-3 py-2 text-sm" onClick={() => void load(next)}>Load older grounding</button>}{passage && <pre className="whitespace-pre-wrap rounded-md bg-neutral-50 p-3 text-sm">{passage}</pre>}</section>;
}
