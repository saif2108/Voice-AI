"use client";
import { RequestHandoff } from "../../claim-supervision/handoff-queue";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { ClaimError, claimBase, claimFile, claimRequest } from "../../lib/claims";
import { downloadClaimBlob } from "../../lib/claim-download";
import { createClaimRequestGuard } from "../../lib/claim-request-guard";
import { clearPendingOperation, resolvePendingOperation } from "../../lib/claim-operation";
import { callContentKey, formatDuration, mediaActionReason, mediaOperationStorageKey, recordingPlayable, type Analysis, type CallLeg, type History, type Transcript } from "../../lib/call-history";

export function CallAttempt({ leg, canSupervise, refresh }: { leg: CallLeg; canSupervise: boolean; refresh: () => void }) {
  return <CallAttemptContent key={callContentKey(leg, canSupervise)} leg={leg} canSupervise={canSupervise} refresh={refresh} />;
}

function CallAttemptContent({ leg, canSupervise, refresh }: { leg: CallLeg; canSupervise: boolean; refresh: () => void }) {
  const [open, setOpen] = useState(false);
  const [transcript, setTranscript] = useState<Transcript | null>(null);
  const [transcriptSource, setTranscriptSource] = useState("runtime_conversation");
  const [transcriptHasMore, setTranscriptHasMore] = useState(false);
  const [analyses, setAnalyses] = useState<Analysis[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [audio, setAudio] = useState("");
  const [detail, setDetail] = useState<{ events: { kind: string; received_at: string }[]; operations: { action: string; reason: string; created_at: string }[] } | null>(null);
  const audioRef = useRef("");
  const contentRequests = useRef(createClaimRequestGuard());
  const detailRequests = useRef(createClaimRequestGuard());
  const downloads = useRef<Array<() => void>>([]);
  const base = `${claimBase(leg.claim_id)}/call-history/${leg.attempt_id}`;
  useEffect(() => { const resources = downloads.current; const content = contentRequests.current, details = detailRequests.current; return () => { content.invalidate(); details.invalidate(); if (audioRef.current) URL.revokeObjectURL(audioRef.current); resources.forEach((release) => release()); }; }, []);
  async function loadDetail() {
    const isCurrent = detailRequests.current.start();
    try { const result = await claimRequest<NonNullable<typeof detail>>(`${base}/detail`); if (isCurrent()) setDetail(result); }
    catch (e) { if (isCurrent()) setError(e instanceof Error ? e.message : "Call detail unavailable"); }
  }
  async function loadTranscript(offset = 0, source = transcriptSource) {
    const isCurrent = contentRequests.current.start();
    setBusy(true); setError("");
    try {
      const result = await claimRequest<Transcript>(`${base}/transcript?limit=100&offset=${offset}&source=${source}`);
      if (!isCurrent()) return;
      if (offset && transcript && transcript.revision !== result.revision) {
        setTranscript(null);
        throw new Error("Transcript changed. Read the transcript again from the beginning.");
      }
      const nextAnalyses = source === "runtime_conversation" ? await claimRequest<Analysis[]>(`${base}/analyses`) : [];
      if (!isCurrent()) return;
      setTranscriptHasMore(result.segments.length === 100);
      setTranscript((old) => offset && old && old.revision === result.revision ? { ...result, segments: [...old.segments, ...result.segments] } : result);
      setAnalyses(nextAnalyses);
    } catch (e) { if (isCurrent()) setError(e instanceof Error ? e.message : "Transcript unavailable"); }
    finally { if (isCurrent()) setBusy(false); }
  }
  async function command(action: string, analysisId?: string) {
    const isCurrent = contentRequests.current.start();
    setBusy(true); setError("");
    const storageKey = mediaOperationStorageKey(leg.attempt_id, action, analysisId);
    const body = JSON.stringify({ expected_revision: leg.media.revision, action, reason: mediaActionReason(action), analysis_id: analysisId ?? null });
    const operation = resolvePendingOperation(sessionStorage, storageKey, body);
    if (!operation) { setBusy(false); return; }
    try {
      await claimRequest(`${base}/commands`, { method: "POST", body: operation.body, headers: { "Idempotency-Key": operation.key } });
      clearPendingOperation(sessionStorage, storageKey);
      if (!isCurrent()) return;
      refresh(); setTranscript(null); setAnalyses([]);
    } catch (e) {
      if (e instanceof ClaimError && e.status < 500) clearPendingOperation(sessionStorage, storageKey);
      if (isCurrent()) setError(e instanceof Error ? e.message : "Operation failed; retry to resolve the same operation");
    } finally { if (isCurrent()) setBusy(false); }
  }
  async function media(download: boolean) {
    const isCurrent = contentRequests.current.start();
    setBusy(true); setError("");
    try {
      const blob = await claimFile(`${base}/recording?download=${download}`);
      if (!isCurrent()) return;
      if (download) {
        downloads.current.push(downloadClaimBlob(blob, blob.type.includes("wav") ? "recording.wav" : "recording.ogg"));
      } else { if (audioRef.current) URL.revokeObjectURL(audioRef.current); const url = URL.createObjectURL(blob); audioRef.current = url; setAudio(url); }
    } catch (e) { if (isCurrent()) setError(e instanceof Error ? e.message : "Recording unavailable"); }
    finally { if (isCurrent()) setBusy(false); }
  }
  return <article className="space-y-3 rounded border p-4">
    <button type="button" aria-expanded={open} onClick={() => { setOpen(!open); if (!open && canSupervise) void loadDetail(); }} className="text-left font-semibold">Attempt {leg.number} — {leg.outcome}</button>
    <p>Connected: {leg.connected_at ?? "Unverified"} · Ended: {leg.ended_at ?? "Unverified"} · {formatDuration(leg.duration_seconds)}</p>
    <p>Recording: {leg.media.recording_state} · Consent: {leg.media.consent} · Transcript: {leg.media.transcript_state} ({leg.media.transcript_source})</p>
    <p>Recording provider: {leg.media.provider ?? "unavailable"} · Audio transcription: {leg.media.audio_state ?? "unavailable"} ({leg.media.audio_provider ?? "no configured provider"})</p>
    {open && <><dl className="break-all text-sm"><dt>Call attempt</dt><dd>{leg.attempt_id}</dd><dt>Claim session</dt><dd>{leg.claim_session_id}</dd><dt>Runtime session</dt><dd>{leg.runtime_session_id}</dd></dl>
      <p>Retention deadline: {leg.media.expires_at ?? "Not initialized"}. {leg.media.error_code}</p>
      {canSupervise && <RequestHandoff claim={leg.claim_id} attempt={leg.attempt_id} active={leg.state === "connected"} />}
      {!canSupervise ? <p>Recordings, transcripts, consent and analysis require an owner or admin.</p> : <>
        {detail && <details><summary>Provider events and media audit</summary>{detail.events.map((e, i) => <p key={i}>{e.kind} · received {e.received_at}</p>)}{detail.operations.map((o, i) => <p key={i}>{o.action}: {o.reason} · {o.created_at}</p>)}{detail.events.length === 0 && <p>No verified provider callbacks received.</p>}</details>}
        <p>Call-contact permission does not authorize recording. Request recording consent, give the notice, then record the customer’s explicit decision. This control records the operator’s attestation; it does not obtain consent by itself.</p>
        <div className="flex flex-wrap gap-3">
          {!(leg.media.recording_state === "deleted" || leg.media.recording_state === "expired") && <>
            <button disabled={busy || leg.media.consent === "granted" || leg.media.consent === "requested"} onClick={() => command("requested")}>Request recording consent</button>
            <button disabled={busy || leg.media.consent !== "requested"} onClick={() => command("granted")}>Record explicit grant</button>
            <button disabled={busy || leg.media.consent !== "requested"} onClick={() => command("denied")}>Record denial</button>
            <button disabled={busy || leg.media.consent !== "granted"} onClick={() => command("withdrawn")}>Withdraw recording consent</button>
            <button disabled={busy || !["completed", "busy", "no_answer", "failed", "cancelled"].includes(leg.state)} onClick={() => command("delete")}>Delete call artifacts</button>
          </>}
          <button disabled={busy || (!leg.media.error_code && (!["failed", "unavailable"].includes(leg.media.recording_state) || leg.media.consent !== "granted"))} onClick={() => command("retry")}>Retry artifact processing</button>
          <button disabled={busy || !recordingPlayable(leg.media)} onClick={() => media(false)}>Load private playback</button>
          <button disabled={busy || !recordingPlayable(leg.media)} onClick={() => media(true)}>Download recording</button>
          <button disabled={busy || ["deleted", "expired"].includes(leg.media.transcript_state)} onClick={() => loadTranscript()}>Read transcript and indicators</button>
        </div>
        <p className="text-sm">Playback requires an available artifact and granted consent. Retry requires a processing error or failed/unavailable recording with granted consent. End and reconcile the call before deleting its artifacts. Deleted/expired artifacts cannot be restored.</p>
        {audio && <audio controls src={audio} onError={() => setError("Audio could not be decoded or played")} />}
        <label>Transcript source<select disabled={busy} value={transcriptSource} onChange={(e) => { setTranscriptSource(e.target.value); void loadTranscript(0, e.target.value); }}><option value="runtime_conversation">Runtime conversation text</option><option value="audio_transcription">Audio transcription (requires provider)</option></select></label>
        {transcript && <section aria-label="Call transcript" className="space-y-2"><h3>Transcript — {transcript.source}, {transcript.status}, revision {transcript.revision}</h3>
          <p>{transcript.source === "runtime_conversation" ? "Runtime conversation text is not an audio transcription." : `Audio transcription provider: ${transcript.provider ?? "unavailable"}.`} Acoustic analysis: unavailable. Conversational indicators currently use runtime text only.</p>
          {transcript.segments.map((s) => <p id={`segment-${s.id}`} key={s.id}><strong>{s.speaker}:</strong> {s.text}{s.start_ms !== null && <span> [{s.start_ms}–{s.end_ms ?? "?"} ms]</span>}{s.confidence !== null && <span> · supplied confidence {s.confidence}</span>}</p>)}
          {transcriptHasMore && <button disabled={busy} onClick={() => loadTranscript(transcript.segments.length)}>Load more transcript</button>}
          {analyses.map((a) => <section key={a.id} className="rounded border p-3"><h4>{a.result.status}{a.stale ? " — STALE" : ""}</h4><p>{a.method} · source revision {a.source_revision} · {a.created_at}</p><p>{a.result.coverage.user_segments} user segments / {a.result.coverage.user_words} words · {a.result.coverage.transcript_state}</p><p>{a.result.limitations}</p>
            {a.result.indicators.map((i) => <p key={i.kind}>{i.kind}: {i.evidence_segment_ids.map((id) => <a key={id} className="underline mr-2" href={`#segment-${id}`}>Source segment {id.slice(0, 8)}</a>)}</p>)}
            {a.reviews.map((r, index) => <p key={index}>{r.action}: {r.reason} · {r.created_at}</p>)}
            <button disabled={busy || a.stale} onClick={() => command("acknowledge", a.id)}>Acknowledge</button>{" "}<button disabled={busy || a.stale} onClick={() => command("dismiss", a.id)}>Dismiss as false positive</button>
          </section>)}
        </section>}
      </>}
    </>}
    {busy && <p role="status">Processing…</p>}{error && <p role="alert">{error}</p>}
  </article>;
}

export default function CallHistoryPanel({ claimId }: { claimId: string }) {
  const requestSequence = useRef(0);
  const [data, setData] = useState<History | null>(null);
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState("");
  const refresh = useCallback((signal?: AbortSignal) => {
    const request = ++requestSequence.current;
    return Promise.resolve().then(() => claimRequest<History>(`${claimBase(claimId)}/call-history?limit=20&offset=${offset}`, { signal }))
      .then((value) => { if (!signal?.aborted && request === requestSequence.current) { setData(value); setError(""); } })
      .catch((e) => { if (!signal?.aborted && request === requestSequence.current) { setData(null); setError(e instanceof Error ? e.message : "Call history unavailable"); } });
  }, [claimId, offset]);
  useEffect(() => { const abort = new AbortController(); void refresh(abort.signal); const poll = setInterval(() => void refresh(abort.signal), 15000); return () => { requestSequence.current += 1; abort.abort(); clearInterval(poll); }; }, [refresh]);
  return <section className="mx-auto max-w-4xl space-y-4 p-6"><h2 className="text-xl font-semibold">Call history</h2><p>Metadata refreshes every 15 seconds. Timestamps are UTC. Queued requests may have no attempts.</p>
    <button onClick={() => void refresh()}>Refresh call history</button>{data?.can_supervise && <Link className="ml-4 underline" href="/claim-supervision">Supervisor monitoring</Link>}
    {error && <p role="alert">{error}</p>}{!data && !error && <p role="status">Loading call history…</p>}
    {data?.items.length === 0 && <p>No call requests for this claim.</p>}
    {data?.items.map((r) => <section key={r.request_id} className="space-y-3"><h3>Request {r.request_id} — {r.state}</h3><p>Created {r.created_at}; scheduled {r.scheduled_at} ({r.timezone})</p>{r.attempts.length === 0 && <p>No call attempt yet.</p>}{r.attempts.map((a) => <CallAttempt key={a.attempt_id} leg={a} canSupervise={data.can_supervise} refresh={() => void refresh()} />)}</section>)}
    <button disabled={!offset} onClick={() => { setData(null); setOffset(Math.max(0, offset - 20)); }}>Previous requests</button>{" "}<button disabled={!data || data.items.length < 20} onClick={() => { setData(null); setOffset(offset + 20); }}>Next requests</button>
  </section>;
}
