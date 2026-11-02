"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import VoiceSession from "../../components/voice-session";
import { ClaimError, claimRequest } from "../../lib/claims";

type VoiceStatus = { session_id: string | null; status: string; settled?: boolean };
type Message = { role: "user" | "assistant"; content: string };

export default function CustomerConversation({ claimId, onChanged, onReview }: {
  claimId: string; onChanged: () => void; onReview: () => void;
}) {
  const [status, setStatus] = useState<VoiceStatus | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const mounted = useRef(true);
  const refreshing = useRef<{ signal?: AbortSignal } | null>(null);
  const requestSequence = useRef(0);
  const changed = useRef(onChanged);
  useEffect(() => { changed.current = onChanged; }, [onChanged]);
  const refresh = useCallback(async (signal?: AbortSignal) => {
    if (refreshing.current && !refreshing.current.signal?.aborted) return;
    const operation = { signal };
    refreshing.current = operation;
    const request = ++requestSequence.current;
    try {
      const next = await claimRequest<VoiceStatus>("/v1/customer/claim/voice", { signal }, true);
      const history = await claimRequest<{ items: Message[] }>("/v1/customer/claim/voice/messages", { signal }, true);
      if (mounted.current && !signal?.aborted && request === requestSequence.current) { setStatus(next); setMessages(history.items); setError(""); }
    } catch (caught) {
      if (mounted.current && !signal?.aborted && request === requestSequence.current && caught instanceof ClaimError && [401, 403].includes(caught.status)) { setStatus(null); setMessages([]); }
      throw caught;
    } finally { if (refreshing.current === operation) refreshing.current = null; }
  }, []);
  useEffect(() => {
    mounted.current = true;
    const abort = new AbortController();
    void refresh(abort.signal).catch((caught: Error) => { if (!abort.signal.aborted) setError(caught.message); });
    return () => { mounted.current = false; abort.abort(); };
  }, [claimId, refresh, retry]);
  const ended = status && ["completed", "failed", "terminated"].includes(status.status);
  return <section aria-label="Claim conversation" className="space-y-4 rounded-xl border p-4">
    <h2 className="text-xl font-semibold">Tell us what happened</h2>
    <p className="text-sm">Speak naturally, interrupt to correct information, or edit the saved form below. Microphone permission is requested only when you start. Ending the conversation opens review and does not submit.</p>
    {error && <p role="alert">{error} <button className="min-h-10 underline" onClick={() => setRetry((value) => value + 1)}>Reload saved conversation</button></p>}
    {!status && !error && <p role="status">Loading saved conversation…</p>}
    {status && (ended ? <div>{status.settled === false ? <><p role="status">The microphone is off. The voice worker is still stopping; please wait before review.</p><button className="min-h-11 underline" onClick={() => setRetry((value) => value + 1)}>Check conversation shutdown</button></> : <><p>Conversation ended. Your saved information is available for review.</p><button className="min-h-11 underline" onClick={onReview}>Review saved intake</button></>}</div> :
      <VoiceSession sessionId={status.session_id ?? ""} customerClaimId={claimId}
        onEnded={() => { setStatus((old) => old ? { ...old, status: "completed" } : old); onReview(); }}
        onConversationChanged={() => { changed.current(); void refresh().catch((caught: Error) => { if (mounted.current) setError(caught.message); }); }} />)}
    {!!messages.length && <details open><summary>Saved conversation</summary><ol className="mt-3 space-y-3" aria-label="Saved conversation messages">{messages.map((message, index) => <li key={index} className="whitespace-pre-wrap break-words rounded border p-3"><strong>{message.role === "user" ? "You" : "Claims assistant"}: </strong>{message.content}</li>)}</ol></details>}
  </section>;
}
