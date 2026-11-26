"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import VoiceSession from "../../components/voice-session";
import { ClaimError, claimRequest } from "../../lib/claims";

type VoiceStatus = { session_id: string | null; status: string; settled?: boolean };
type Message = { role: "user" | "assistant"; content: string };

export default function CustomerConversation({ claimId, onChanged, onReview, eligible = true, pending = false, canBegin, onActiveChanged }: {
  claimId: string; onChanged: () => void; onReview: () => void;
  eligible?: boolean; pending?: boolean; canBegin?: () => boolean; onActiveChanged?: (active: boolean) => void;
}) {
  const [status, setStatus] = useState<VoiceStatus | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [error, setError] = useState("");
  const [creating, setCreating] = useState(false);
  const newConversation = useRef<{ request_id: string; previous_session_id: string; authorize_new_conversation: true } | null>(null);
  const creatingRef = useRef(false);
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
  async function beginNextConversation() {
    if (creatingRef.current || status?.status !== "completed" || status.settled === false || !status.session_id) return;
    creatingRef.current = true; setCreating(true); setError("");
    // Keep the same receipt after an uncertain response; never create a duplicate intake.
    newConversation.current ??= { request_id: crypto.randomUUID(), previous_session_id: status.session_id, authorize_new_conversation: true };
    try {
      await claimRequest("/v1/customer/claim/voice-new", { method: "POST", headers: { "X-Claim-Context": claimId }, body: JSON.stringify(newConversation.current) }, true);
      newConversation.current = null;
      if (mounted.current) await refresh();
    } catch (caught) {
      if (caught instanceof ClaimError && caught.status < 500) newConversation.current = null;
      if (mounted.current) setError(caught instanceof Error ? caught.message : "Could not prepare the next conversation. Your saved history is preserved.");
    } finally { creatingRef.current = false; if (mounted.current) setCreating(false); }
  }
  const ended = status && ["completed", "failed", "terminated"].includes(status.status);
  return <section aria-label="Claim conversation" className="space-y-4 rounded-xl border p-4">
    <h2 className="text-xl font-semibold">Tell us what happened</h2>
    <p className="text-sm">Speak naturally, interrupt to correct information, or edit the saved form below. Microphone permission is requested only when you start. Ending the conversation opens review and does not submit.</p>
    <p className="text-sm">Human assistance is not available through browser voice. You can stop and continue using the claim form.</p>
    {!eligible && <p role="status">This claim is currently read-only. Voice cannot be started for this claim; saved conversation history remains available.</p>}
    {error && <p role="alert">{error} <button className="min-h-10 underline" onClick={() => setRetry((value) => value + 1)}>Reload saved conversation</button></p>}
    {!status && !error && <p role="status">Loading saved conversation…</p>}
    {status && (ended ? <div>{status.settled === false ? <><p role="status">The microphone is off. The voice worker is still stopping; please wait before review.</p><button className="min-h-11 underline" onClick={() => setRetry((value) => value + 1)}>Check conversation shutdown</button></> : <><p>Conversation ended. Your saved information is available for review.</p><button className="min-h-11 underline" onClick={onReview}>Review saved intake</button>{status.status === "completed" && <button disabled={creating} className="ml-3 min-h-11 underline disabled:opacity-40" onClick={() => void beginNextConversation()}>{creating ? "Preparing conversation…" : "Prepare another conversation"}</button>}<p className="text-sm">Preparing another conversation preserves history and does not start the microphone or submit your claim.</p></>}</div> :
      <VoiceSession sessionId={status.session_id ?? ""} customerClaimId={claimId}
        canStart={() => eligible && !pending && (!canBegin || canBegin())} onActiveChanged={onActiveChanged}
        onEnded={() => { setStatus((old) => old ? { ...old, status: "completed" } : old); onReview(); }}
        onConversationChanged={() => { changed.current(); void refresh().catch((caught: Error) => { if (mounted.current) setError(caught.message); }); }} />)}
    {!!messages.length && <details open><summary>Saved conversation</summary><ol className="mt-3 space-y-3" aria-label="Saved conversation messages">{messages.map((message, index) => <li key={index} className="whitespace-pre-wrap break-words rounded border p-3"><strong>{message.role === "user" ? "You" : "Claims assistant"}: </strong>{message.content}</li>)}</ol></details>}
  </section>;
}
