"use client";

import { useEffect, useRef, useState } from "react";
import { Mic, MicOff, Volume2, ShieldCheck } from "lucide-react";
import { conversationIsActive, createClaimConversation, initialConversationState, type CustomerVoiceAdapter, type ConversationPhase } from "../../lib/claim-conversation";

const labels: Record<ConversationPhase, string> = {
  ready: "Ready to begin", connecting: "Connecting to your assistant…", listening: "Listening — speak naturally",
  thinking: "Your assistant is thinking…", speaking: "Your assistant is speaking", interrupting: "Stopping the current response…",
  pausing: "Pausing your conversation…", paused: "Conversation paused", reconnecting: "Reconnecting to your assistant…",
  ending: "Ending your conversation…", ended: "Conversation ended", error: "Voice needs your attention",
};
const button = "min-h-11 rounded-lg border border-neutral-300 px-4 py-2 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 disabled:cursor-not-allowed disabled:opacity-45";

/** No staff VoiceSession fallback. Supply an adapter only after the customer
 * authorization, readiness and server-control contracts are implemented. */
export default function CustomerConversation({ claimId, eligible, onReview, onActiveChanged, adapter, pending = false, canBegin }: {
  claimId: string; eligible: boolean; onReview: () => void;
  onActiveChanged: (active: boolean) => void; adapter?: CustomerVoiceAdapter;
  pending?: boolean; canBegin?: () => boolean;
}) {
  const [state, setState] = useState(initialConversationState);
  const controller = useRef<ReturnType<typeof createClaimConversation> | null>(null);
  useEffect(() => {
    const active = createClaimConversation(claimId, adapter);
    controller.current = active;
    const publish = () => {
      const next = active.getSnapshot();
      onActiveChanged(conversationIsActive(next));
      setState(next);
    };
    const unsubscribe = active.subscribe(publish);
    // A fresh effect instance handles StrictMode replay without retaining a
    // disposed connection controller or acquiring a microphone on mount.
    queueMicrotask(() => { if (controller.current === active) publish(); });
    const visibility = () => {
      if (!document.hidden) return;
      const phase = active.getSnapshot().phase;
      if (["listening", "thinking", "speaking"].includes(phase)) void active.pause();
      else if (phase === "connecting" || phase === "reconnecting") void active.end();
    };
    document.addEventListener("visibilitychange", visibility);
    return () => { unsubscribe(); document.removeEventListener("visibilitychange", visibility); active.dispose(); if (controller.current === active) { controller.current = null; onActiveChanged(false); } };
  }, [claimId, adapter, onActiveChanged]);
  const available = !!adapter && eligible;
  const running = ["listening", "thinking", "speaking"].includes(state.phase);
  const hasSession = !!state.sessionId && state.phase !== "ended";
  const resume = hasSession && ["paused", "error"].includes(state.phase);
  return <aside className="min-w-0 space-y-5 rounded-2xl border border-neutral-200 bg-neutral-50 p-4 sm:p-6 lg:sticky lg:top-4" aria-labelledby="claim-assistant-heading">
    <div><p className="text-xs font-medium uppercase tracking-wide text-neutral-500">Virtual claims assistant</p><h2 id="claim-assistant-heading" className="mt-1 text-xl font-semibold">Let’s record your claim</h2><p className="mt-2 text-sm text-neutral-600">When voice is available, speak naturally while your saved claim details appear alongside the conversation.</p></div>
    {!adapter && <p id="claim-voice-availability" role="status" className="rounded-lg border border-amber-200 bg-white p-3 text-sm">Browser voice assistance is not available for secure claim links yet. Your microphone will stay off. You can enter and save your information in the Claim Form, then review it.</p>}
    {!eligible && <p role="status" className="text-sm">This claim is currently read-only. Your claims operator can explain the next step.</p>}
    <div className="rounded-xl border bg-white p-4">
      <div className="flex items-center gap-3">{state.playbackActive ? <Volume2 aria-hidden="true" className="h-6 w-6 shrink-0" /> : state.microphoneActive ? <Mic aria-hidden="true" className="h-6 w-6 shrink-0" /> : <MicOff aria-hidden="true" className="h-6 w-6 shrink-0" />}<div role="status" aria-live="polite"><p className="font-medium">{adapter ? labels[state.phase] : "Voice unavailable"}</p><p className="mt-1 text-sm text-neutral-600">Microphone {state.microphoneActive ? "on" : "off"} · Audio {state.playbackActive ? "playing" : "not playing"}</p></div></div>
      <p className="mt-3 text-sm text-neutral-600">Microphone permission is required for voice and is requested only when you start. No recording or transcript availability is promised here.</p>
    </div>
    {state.error && <p role="alert" className="rounded-lg border border-red-200 bg-white p-3 text-sm text-red-700">{state.error}</p>}
    {(state.phase === "ready" || state.retryStartAllowed) && <button type="button" aria-describedby={!adapter ? "claim-voice-availability" : undefined} disabled={!available || pending} onClick={() => { if (!canBegin || canBegin()) void controller.current?.start(); }} className={`${button} w-full bg-neutral-950 text-white`}>{state.retryStartAllowed ? "Try Start Claim again" : "Start Claim"}</button>}
    <div className="grid grid-cols-2 gap-2">
      <button type="button" disabled={!available || !["thinking", "speaking"].includes(state.phase)} onClick={() => void controller.current?.interrupt()} className={`${button} col-span-2`}>Interrupt response</button>
      <button type="button" disabled={!available || (!running && !resume)} onClick={() => { if (resume) void controller.current?.resume(); else void controller.current?.pause(); }} className={button}>{resume ? state.phase === "paused" ? "Resume" : "Reconnect" : "Pause"}</button>
      <button type="button" disabled={!adapter || (!hasSession && state.phase !== "connecting") || ["ending", "ended"].includes(state.phase)} onClick={() => void controller.current?.end()} className={`${button} text-red-700`}>{state.phase === "connecting" ? "Cancel connection" : "End session"}</button>
    </div>
    {state.phase === "paused" && <p role="status" className="text-sm">Your microphone and assistant audio are off. Saved claim progress is preserved. Select Resume when you are ready.</p>}
    {state.phase === "ended" && <p role="status" className="text-sm">Your voice interaction has ended. Review your saved information before confirming. Ending voice does not submit a claim.</p>}
    <button type="button" onClick={onReview} className={`${button} w-full bg-white`}>Review saved claim</button>
    <section aria-labelledby="claim-transcript-heading"><h3 id="claim-transcript-heading" className="text-sm font-semibold">Conversation transcript</h3><p className="mt-1 text-xs text-neutral-500">Text appears only when supplied by the voice service. Assistant text alone does not confirm that audio was heard.</p><div role="log" aria-label="Conversation transcript" aria-live="polite" className="mt-3 max-h-72 space-y-3 overflow-y-auto overscroll-contain break-words">{state.transcript.length ? state.transcript.map((line) => <div key={line.id} className="rounded-lg border bg-white p-3 text-sm"><p className="font-medium">{line.speaker === "customer" ? "You" : "Assistant"}{!line.final && " · In progress"}</p><p className="mt-1 whitespace-pre-wrap">{line.text}</p></div>) : <p className="text-sm text-neutral-600">No transcript is available.</p>}</div></section>
    <details className="text-sm"><summary className="min-h-11 cursor-pointer py-2 font-medium"><ShieldCheck aria-hidden="true" className="mr-2 inline h-4 w-4" />Your privacy and controls</summary><p className="mt-2 text-neutral-600">Keep your secure link private. Saved details and evidence are available to authorized claims staff. Microphone access is optional while voice is unavailable. Use the explicit controls when voice is supported; spoken pause, resume and end commands are not available yet.</p></details>
  </aside>;
}
