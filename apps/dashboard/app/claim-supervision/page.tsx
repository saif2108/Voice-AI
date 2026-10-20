"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import HandoffQueue from "./handoff-queue";
import { API_BASE_URL, projectApiPath } from "../lib/api";
import { claimRequest } from "../lib/claims";
import type { CallLeg } from "../lib/call-history";
import { CallAttempt } from "../claim-management/[claimId]/call-history";

type Metrics = { requests: number; attempts: number; request_states: Record<string, number>; attempt_states: Record<string, number>; normalized_outcomes: Record<string, number>; processing_jobs: Record<string, number>; audio_transcript_states: Record<string, number>; uninitialized_attempts: number; rates: Record<string, number | null>; duration: { mean_seconds: number | null; measured_attempts: number; total_attempts: number; coverage: number | null }; artifact_states: { recording: string; transcript: string; count: number }[]; reconciliation_attempts: number; provider_health: string; acoustic_analysis: string; cohort: string };
type Results = { items: CallLeg[] };
export default function SupervisorMonitoring() {
  const [start, setStart] = useState(() => new Date(Date.now() - 7 * 86400000).toISOString().slice(0, 16));
  const [end, setEnd] = useState(() => new Date(Date.now() + 60000).toISOString().slice(0, 16));
  const [reference, setReference] = useState("");
  const [outcome, setOutcome] = useState("");
  const [processing, setProcessing] = useState("");
  const [query, setQuery] = useState(() => new URLSearchParams({ start: `${start}:00Z`, end: `${end}:00Z` }).toString());
  const [offset, setOffset] = useState(0);
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [results, setResults] = useState<Results | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const refresh = useCallback((signal?: AbortSignal) => {
    return Promise.resolve().then(() => {
      if (signal?.aborted) return;
      setBusy(true); setError("");
      const base = `${API_BASE_URL}${projectApiPath("/supervision")}`;
      const filters = new URLSearchParams(query);
      const aggregate = new URLSearchParams(query); aggregate.delete("outcome"); aggregate.delete("processing");
      return Promise.all([claimRequest<Metrics>(`${base}/metrics?${aggregate}`, { signal }), claimRequest<Results>(`${base}/calls?${filters}&limit=25&offset=${offset}`, { signal })]);
    }).then((data) => { if (data && !signal?.aborted) { setMetrics(data[0]); setResults(data[1]); } })
      .catch((e) => { if (!signal?.aborted) { setResults(null); setMetrics(null); setError(e instanceof Error ? e.message : "Supervisor data unavailable"); } })
      .finally(() => { if (!signal?.aborted) setBusy(false); });
  }, [query, offset]);
  useEffect(() => { const abort = new AbortController(); void refresh(abort.signal); return () => abort.abort(); }, [refresh]);
  return <main className="mx-auto max-w-5xl space-y-5 p-8"><Link className="underline" href="/claim-management">Claim management</Link><h1 className="text-2xl font-semibold">Supervisor monitoring</h1>
    <p>Owner/admin only. Persisted call data; UTC half-open ranges, maximum 90 days. No live provider-health probe or acoustic analysis is configured.</p>
    <HandoffQueue />
    <form className="flex flex-wrap gap-4" onSubmit={(e) => { e.preventDefault(); const values = new URLSearchParams({ start: `${start}:00Z`, end: `${end}:00Z` }); if (reference) values.set("reference", reference); if (outcome) values.set("outcome", outcome); if (processing) values.set("processing", processing); setOffset(0); setQuery(values.toString()); }}>
      <label>From (UTC)<input required type="datetime-local" value={start} onChange={(e) => setStart(e.target.value)} /></label>
      <label>To exclusive (UTC)<input required type="datetime-local" value={end} onChange={(e) => setEnd(e.target.value)} /></label>
      <label>Exact claim reference<input value={reference} maxLength={64} onChange={(e) => setReference(e.target.value)} /></label>
      <label>Attempt state / outcome<select value={outcome} onChange={(e) => setOutcome(e.target.value)}><option value="">All</option>{["completed", "failed", "busy", "no_answer", "cancelled", "uncertain", "connected", "preparing", "dialing", "ending", "interrupted", "unknown"].map((v) => <option key={v}>{v}</option>)}</select></label>
      <label>Recording state<select value={processing} onChange={(e) => setProcessing(e.target.value)}><option value="">All</option>{["not_requested", "awaiting_consent", "queued", "recording", "processing", "available", "failed", "unavailable", "deleted", "expired"].map((v) => <option key={v}>{v}</option>)}</select></label>
      <button disabled={busy}>Apply filters</button>
    </form><button disabled={busy} onClick={() => void refresh()}>Refresh monitoring</button>
    {busy && <p role="status">Loading persisted metrics…</p>}{error && <p role="alert">{error}</p>}
    {metrics && <section className="space-y-3 rounded border p-4"><h2>Call analytics</h2><p>{metrics.cohort}. State/recording filters apply to the detail list; summary remains the complete selected claim/time cohort.</p>
      <p>Requests: {metrics.requests} · Attempts: {metrics.attempts} · Reconciliation needed: {metrics.reconciliation_attempts}</p>
      <h3>Request states</h3><ul>{Object.entries(metrics.request_states).map(([key, count]) => <li key={key}>{key}: {count}</li>)}</ul>
      <h3>Attempt states</h3><ul>{Object.entries(metrics.attempt_states).map(([key, count]) => <li key={key}>{key}: {count}</li>)}</ul>
      <h3>Normalized outcomes</h3><ul>{Object.entries(metrics.normalized_outcomes).map(([key, count]) => <li key={key}>{key}: {count}</li>)}</ul>
      <h3>Rates (denominator is named)</h3><ul>{Object.entries(metrics.rates).map(([key, value]) => <li key={key}>{key}: {value === null ? "Unavailable — no observations" : `${(value * 100).toFixed(1)}%`}</li>)}</ul>
      <p>Average connected duration: {metrics.duration.mean_seconds === null ? "Unavailable" : `${metrics.duration.mean_seconds.toFixed(1)} seconds`}. Coverage: {metrics.duration.measured_attempts}/{metrics.duration.total_attempts} attempts.</p>
      <h3>Artifact processing</h3><ul>{metrics.artifact_states.map((a) => <li key={`${a.recording}:${a.transcript}`}>Recording {a.recording} / transcript {a.transcript}: {a.count}</li>)}</ul>
      <p>Awaiting artifact initialization: {metrics.uninitialized_attempts}. Shared recording/transcript processing jobs:</p><ul>{Object.entries(metrics.processing_jobs).map(([key, count]) => <li key={key}>{key}: {count}</li>)}</ul>
      <h3>Audio transcription processing</h3><ul>{Object.entries(metrics.audio_transcript_states).map(([key, count]) => <li key={key}>{key}: {count}</li>)}</ul>
      <p>Provider health: {metrics.provider_health}. Acoustic analysis: {metrics.acoustic_analysis}. Transcript-derived cues appear in each attempt and must not inform fraud or adjudication decisions.</p>
    </section>}
    {results?.items.length === 0 && <p>No call attempts in this range.</p>}
    {results?.items.map((leg) => <section key={leg.attempt_id}><Link className="underline" href={`/claim-management/${leg.claim_id}`}>{leg.claim_reference}</Link><CallAttempt leg={leg} canSupervise refresh={() => void refresh()} /></section>)}
    <button disabled={busy || offset === 0} onClick={() => setOffset(Math.max(0, offset - 25))}>Previous attempts</button>{" "}<button disabled={busy || !results || results.items.length < 25} onClick={() => setOffset(offset + 25)}>Next attempts</button>
  </main>;
}
