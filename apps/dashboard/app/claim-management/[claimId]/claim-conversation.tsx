"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import VoiceSession from "../../components/voice-session";
import { API_BASE_URL, projectApiPath } from "../../lib/api";
import { claimBase, claimRequest, type Snapshot } from "../../lib/claims";
import { activeAttempt, claimCapable, conversationItems, createClaimConversation, terminalRuntime, type ClaimBinding, type ClaimVersion, type ConversationMessage } from "../../lib/staff-claim-conversation";

type Choice = { agentId: string; agentName: string; version: ClaimVersion };
type Controller = ReturnType<typeof createClaimConversation>;
const button = "min-h-11 rounded-md border px-4 py-2 text-sm font-medium disabled:opacity-50";

export default function ClaimConversation({ claimId, snapshot }: { claimId: string; snapshot: Snapshot | null }) {
  const [binding, setBinding] = useState<ClaimBinding | null>(null);
  const [choices, setChoices] = useState<Choice[]>([]);
  const [selection, setSelection] = useState("");
  const [messages, setMessages] = useState<ConversationMessage[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [mediaEnabled, setMediaEnabled] = useState(false);
  const [active, setActive] = useState(false);
  const [ending, setEnding] = useState(false);
  const [pending, setPending] = useState(false);
  const controller = useRef<Controller | null>(null);
  const epoch = useRef(0);
  const locked = useRef(false);
  const activity = useRef<Promise<unknown>>(Promise.resolve());
  const bindingRef = useRef(binding);
  const transcriptSequence = useRef(0);
  const canEdit = snapshot?.claim.claim_id === claimId && snapshot.permissions?.can_edit === true;

  const refreshMessages = useCallback(async () => {
    const current = controller.current, id = bindingRef.current?.runtime.id;
    if (!current || !id) return;
    const generation = epoch.current, request = ++transcriptSequence.current;
    try {
      const saved = await current.messages(id);
      if (generation === epoch.current && request === transcriptSequence.current && id === bindingRef.current?.runtime.id) setMessages(saved);
    } catch (caught) { if (generation === epoch.current) setError(caught instanceof Error ? caught.message : "Unable to refresh saved transcript."); }
  }, []);

  useEffect(() => {
    const generation = ++epoch.current;
    let stopped = false;
    // Defer setup so Strict Mode cleanup can invalidate the first read.
    void Promise.resolve().then(async () => {
      if (stopped) return;
      setLoading(true); setBinding(null); bindingRef.current = null; setMediaEnabled(false); setMessages([]); setError("");
      try {
        const userId = localStorage.getItem("xymphony_user_id") ?? "";
        if (!userId) throw new Error("Sign in again to identify the staff conversation owner.");
        const base = `${API_BASE_URL}${projectApiPath("")}`;
        const current = createClaimConversation({ request: claimRequest, projectBase: base, claimBase: claimBase(claimId), claimId, userId,
          storage: sessionStorage, storageKey: `xymphony:staff-conversation:${base}:${userId}:${claimId}` });
        controller.current = current;
        const restored = await current.restore();
        if (stopped || generation !== epoch.current) return;
        setBinding(restored); bindingRef.current = restored;
        setEnding(current.isEnding());
        setPending(current.hasPending());
        if (restored && activeAttempt(restored.attempt) && !terminalRuntime(restored.runtime) && !current.hasPending()) {
          try {
            await current.canResume(restored.runtime);
            if (stopped || generation !== epoch.current) return;
            setMediaEnabled(true);
          } catch (caught) { if (!stopped && generation === epoch.current) setError(caught instanceof Error ? caught.message : "Unable to restore this claims agent version."); }
        }
        if (restored) void refreshMessages();
        const agents = await conversationItems<{ id: string; name: string }>(claimRequest, `${base}/agents`);
        const available = (await Promise.all(agents.map(async (agent) => {
          const versions = await conversationItems<ClaimVersion>(claimRequest, `${base}/agents/${agent.id}/versions`);
          return versions.filter(claimCapable).map((version) => ({ agentId: agent.id, agentName: agent.name, version }));
        }))).flat();
        if (!stopped && generation === epoch.current) {
          setChoices(available); setSelection(available[0]?.version.id ?? "");
        }
      } catch (caught) { if (!stopped && generation === epoch.current) setError(caught instanceof Error ? caught.message : "Unable to restore conversation."); }
      finally { if (!stopped && generation === epoch.current) setLoading(false); }
    });
    return () => { stopped = true; epoch.current = generation + 1; controller.current = null; };
  }, [claimId, refreshMessages]);

  useEffect(() => {
    if (!binding) return;
    // Turn notifications refresh immediately; polling also catches a final persisted turn after End.
    const timer = setInterval(() => { void refreshMessages(); }, 5000);
    return () => clearInterval(timer);
  }, [binding, refreshMessages]);

  async function command(kind: "prepare" | "pause" | "end") {
    const current = controller.current;
    if (!current || locked.current) return;
    locked.current = true;
    const generation = epoch.current;
    setBusy(kind); setError(""); setNotice("");
    try {
      if (kind !== "prepare") {
        // Run VoiceSession's real disconnect cleanup before server completion.
        flushSync(() => { setMediaEnabled(false); setActive(false); });
        await activity.current;
        if (kind === "end") {
          setEnding(true);
          await current.end(bindingRef.current);
          if (generation !== epoch.current) return;
          const restored = await current.restore();
          if (generation !== epoch.current) return;
          setBinding(restored); bindingRef.current = restored; setEnding(false);
          setNotice("Conversation ended. Saved transcript and claim fields remain available. Review the form before completing the claim.");
        } else if (bindingRef.current) {
          await current.pause(bindingRef.current);
          if (generation !== epoch.current) return;
          setMediaEnabled(true); setNotice("Conversation paused. Microphone off; use Start voice to resume.");
        }
      } else {
        const selected = choices.find((choice) => choice.version.id === selection);
        // An uncertain preparation can be retried even if its version disappears from the selector.
        if (!selected && !current.hasPending()) throw new Error("Select a published claims agent version.");
        const prepared = await current.prepare(selected?.agentId ?? "", selected?.version ?? { id: "", status: "", version_n: 0 });
        if (generation !== epoch.current) return;
        setBinding(prepared); bindingRef.current = prepared; setMediaEnabled(true);
        setNotice("Conversation is bound to this claim. Start voice below when you are ready to enable the microphone.");
      }
      if (generation === epoch.current) await refreshMessages();
    } catch (caught) {
      if (generation === epoch.current) setError(`${caught instanceof Error ? caught.message : "Conversation operation failed."} Retry the same action to reconcile its saved result.`);
    } finally { if (generation === epoch.current) { setBusy(""); setPending(current.hasPending()); } locked.current = false; }
  }

  const onActiveChanged = useCallback((value: boolean) => {
    setActive(value);
    const current = controller.current, linked = bindingRef.current, generation = epoch.current;
    if (!value || !current || !linked || linked.attempt.status !== "pending") return;
    activity.current = current.markActive(linked).then((updated) => {
      if (generation === epoch.current) { setBinding(updated); bindingRef.current = updated; }
    }).catch((caught: unknown) => {
      if (generation === epoch.current) {
        setMediaEnabled(false); setActive(false);
        setPending(current.hasPending());
        setError(`${caught instanceof Error ? caught.message : "Claim attempt could not be activated."} Voice stopped. Retry Start Conversation or End conversation to reconcile.`);
      }
    });
  }, []);

  const linkedActive = !!binding && binding.attempt.claim_id === claimId && activeAttempt(binding.attempt);
  const savedMessages = binding?.attempt.claim_id === claimId ? messages : [];
  return <aside aria-labelledby="claim-conversation-heading" className="order-first min-w-0 space-y-4 rounded-xl border bg-white p-4 [overflow-wrap:anywhere] sm:p-6 xl:sticky xl:top-4 xl:order-none xl:self-start">
    <h2 id="claim-conversation-heading" className="text-xl font-semibold">Claim conversation</h2>
    <p className="text-sm text-neutral-600">Speak with the claims agent while reviewing this form. Saved proposals appear through live updates; your unsaved edits stay in place.</p>
    <p className="text-xs text-neutral-500">Bound claim: {snapshot?.claim.claim_reference ?? claimId}</p>
    {loading && <p role="status">Restoring staff conversation…</p>}
    {error && <p role="alert" className="rounded border border-red-200 p-3 text-sm text-red-700">{error}</p>}
    {notice && <p role="status" className="text-sm">{notice}</p>}
    {!loading && !mediaEnabled && !ending && canEdit && <div className="space-y-3">
      {!linkedActive && !pending && <label className="block text-sm">Published claims agent
        <select className="mt-1 min-h-11 w-full rounded border bg-white p-2" disabled={!!busy} value={selection} onChange={(event) => setSelection(event.target.value)}>
          <option value="">Choose a published claims agent</option>
          {choices.map((choice) => <option key={choice.version.id} value={choice.version.id}>{choice.agentName} · Version {choice.version.version_n}</option>)}
        </select>
      </label>}
      {!choices.length && !pending && !linkedActive && <p className="text-sm">Publish an agent version with propose_claim_fields enabled to start.</p>}
      <button type="button" className={button} disabled={!!busy || (!selection && !pending && !linkedActive)} onClick={() => void command("prepare")}>{busy === "prepare" ? "Preparing conversation…" : pending ? "Retry Start Conversation" : "Start Conversation"}</button>
      <p className="text-xs text-neutral-500">Preparation does not enable your microphone.</p>
    </div>}
    {mediaEnabled && binding && linkedActive && !terminalRuntime(binding.runtime) && !ending && canEdit && <>
      <VoiceSession key={binding.runtime.id} sessionId={binding.runtime.id} onConversationChanged={() => { void refreshMessages(); }} onActiveChanged={onActiveChanged} />
      <p className="text-xs text-neutral-500">Start voice enables the microphone. Stop voice pauses capture and keeps this conversation available.</p>
    </>}
    {(linkedActive || pending || ending) && <div className="flex flex-wrap gap-2">
      {linkedActive && !ending && <button type="button" className={button} disabled={!!busy} onClick={() => void command("pause")}>Pause conversation{active ? " (microphone on)" : ""}</button>}
      <button type="button" className={button} disabled={!!busy} onClick={() => void command("end")}>{busy === "end" ? "Ending conversation…" : ending ? "Retry End conversation" : "End conversation"}</button>
    </div>}
    {!canEdit && snapshot && <p className="text-sm">Voice preparation is unavailable for this claim or your role.</p>}
    <section aria-label="Saved claim conversation" className="space-y-3 border-t pt-4">
      <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="font-medium">Saved transcript</h3><button type="button" className="min-h-10 text-sm underline disabled:opacity-50" disabled={!binding || !!busy} onClick={() => void refreshMessages()}>Refresh transcript</button></div>
      <p className="text-xs text-neutral-500">Server-saved messages from this staff conversation. New turns may take a moment to appear.</p>
      {!savedMessages.length && <p className="text-sm">No saved messages yet.</p>}
      <ol className="max-h-[32rem] space-y-3 overflow-y-auto" aria-live="polite">{savedMessages.filter((message) => ["user", "assistant"].includes(message.role) && message.status === "committed").map((message) => <li key={message.id} className="rounded border p-3 text-sm"><p className="mb-1 font-medium">{message.role === "user" ? "You" : "Claims agent"}</p><p className="whitespace-pre-wrap">{message.parts.filter((part) => part.type === "text").map((part) => part.payload.text ?? "").join("\n")}</p></li>)}</ol>
    </section>
  </aside>;
}
