"use client";

import { useRef, useState } from "react";
import { projectRequest } from "../lib/api";

type Dataset = { document_id: string; name: string; generation_id: string; row_count: number; schema_types: Record<string, string> };
type Version = { id: string; version_n: number; status: string };

export default function DatasetInspector({ versions }: { versions: Version[] }) {
  const [versionId, setVersionId] = useState("");
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [documentId, setDocumentId] = useState("");
  const [query, setQuery] = useState('{"operation":"select","limit":10}');
  const [result, setResult] = useState<unknown>(null);
  const [loaded, setLoaded] = useState(false);
  const [nextOffset, setNextOffset] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const generation = useRef(0);
  async function load(offset = 0) {
    if (!versionId || busy) return;
    const requested = generation.current;
    setBusy(true); setError("");
    try {
      const data = await projectRequest<{items: Dataset[]; next_offset: number | null}>(`/agent-versions/${versionId}/datasets?offset=${offset}`);
      if (generation.current !== requested) return;
      setDatasets(current => offset ? [...current, ...data.items] : data.items); setNextOffset(data.next_offset); setLoaded(true);
    } catch (e) { if (requested === generation.current) setError(e instanceof Error ? e.message : "Unable to load datasets."); }
    finally { setBusy(false); }
  }
  async function execute() {
    if (!versionId || !documentId || busy) return;
    const requested = generation.current;
    setBusy(true); setError(""); setResult(null);
    try {
      const parsed: unknown = JSON.parse(query);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("Query must be a JSON object.");
      const data = await projectRequest<unknown>(`/agent-versions/${versionId}/datasets/${documentId}/query?query_json=${encodeURIComponent(JSON.stringify(parsed))}`);
      if (requested === generation.current) setResult(data);
    } catch (e) { if (requested === generation.current) setError(e instanceof Error ? e.message : "Unable to query dataset."); }
    finally { setBusy(false); }
  }
  const selected = datasets.find(d => d.document_id === documentId);
  return <section className="space-y-3 rounded-xl border bg-white p-5">
    <h2 className="text-lg font-semibold">Structured datasets</h2>
    <p className="text-sm text-neutral-600">Upload CSV or a JSON array of flat objects, wait for indexing, then publish a version with its knowledge base attached. Data stays pinned to that version. Limits: 2 MB, 10,000 rows, 32 columns. Excel is not supported.</p>
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
    <label className="block text-sm">Dataset version<select className="ml-2 rounded-md border p-2" value={versionId} disabled={busy} onChange={e => {generation.current += 1; setVersionId(e.target.value); setDatasets([]); setDocumentId(""); setResult(null); setLoaded(false); setNextOffset(null); setError("");}}><option value="">Choose published version</option>{versions.filter(v => v.status === "published").map(v => <option key={v.id} value={v.id}>v{v.version_n}</option>)}</select></label>
    <button type="button" disabled={!versionId || busy} className="rounded-md border px-3 py-2 text-sm disabled:opacity-50" onClick={() => void load()}>Load datasets</button>
    {busy && <p role="status" className="text-sm">Loading or querying data…</p>}
    {loaded && datasets.length === 0 && <p className="text-sm text-neutral-500">No indexed datasets are attached to this published version.</p>}
    {datasets.length > 0 && <label className="block text-sm">Dataset<select className="ml-2 rounded-md border p-2" value={documentId} disabled={busy} onChange={e => {generation.current += 1; setDocumentId(e.target.value); setResult(null); setError("");}}><option value="">Choose dataset</option>{datasets.map(d => <option key={d.document_id} value={d.document_id}>{d.name} · {d.row_count} rows</option>)}</select></label>}
    {nextOffset !== null && <button type="button" disabled={busy} className="rounded-md border px-3 py-2 text-sm" onClick={() => void load(nextOffset)}>Load older datasets</button>}
    {selected && <><p className="break-all text-xs">Document: {selected.document_id} · Generation: {selected.generation_id}</p><pre className="whitespace-pre-wrap text-xs">{JSON.stringify(selected.schema_types, null, 2)}</pre><label className="block text-sm">Typed dataset query (JSON)<textarea className="mt-1 min-h-32 w-full rounded-md border p-3 font-mono text-xs" disabled={busy} value={query} onChange={e => setQuery(e.target.value)} /></label><p className="text-xs text-neutral-600">Operations: select, count, sum, average, minimum, maximum. Numeric operations require aggregate_column; filters contain column/operator/value. Use columns, sort_by, descending, limit and offset for select. Group aggregates with group_by. Arbitrary SQL and formulas are rejected.</p><button type="button" disabled={busy} className="rounded-md border px-3 py-2 text-sm" onClick={() => void execute()}>Run read-only query</button><p className="text-xs text-neutral-600">To query from the agent, bind the real query_dataset tool to a draft and publish. Give it the document ID shown above; its runtime session determines permitted data.</p></>}
    {result !== null && <pre className="overflow-x-auto whitespace-pre-wrap break-all rounded-md bg-neutral-50 p-3 text-xs">{JSON.stringify(result, null, 2)}</pre>}
  </section>;
}
