/** Frontend adapter boundary, NOT a backend wire contract. No production adapter
 * exists until customer-scoped browser voice and acknowledged controls exist. */
export type ConversationPhase = "ready" | "connecting" | "listening" | "thinking" | "speaking" | "interrupting" | "pausing" | "paused" | "reconnecting" | "ending" | "ended" | "error";
export type ConversationLine = { id: string; revision: number; speaker: "customer" | "assistant"; text: string; final: boolean };
export type ConversationState = {
  phase: ConversationPhase; sessionId: string | null; connectionId: string | null;
  microphoneActive: boolean; playbackActive: boolean; responseId: string | null;
  transcript: ConversationLine[]; error: string; sequence: number;
  retryStartAllowed: boolean;
};
export type VoiceReady = { sessionId: string; connectionId: string; transportReady: boolean; workerReady: boolean; microphoneActive: boolean };
export type ConversationEvent = { sessionId: string; connectionId: string; sequence: number } & (
  | { kind: "thinking"; responseId: string }
  | { kind: "playback"; responseId: string; active: boolean }
  | { kind: "microphone"; active: boolean }
  | { kind: "transcript"; line: ConversationLine; responseId?: string }
  | { kind: "disconnected" }
  | { kind: "error"; code: string }
);
export interface CustomerVoiceConnection {
  ready: VoiceReady;
  /** Synchronously stop local tracks/playback, including queued sound. */
  stopLocalMedia(): void;
  stopPlayback(): void;
  /** Resolve only after the server has acknowledged the respective guarantee. */
  interrupt(signal: AbortSignal): Promise<{ cancelled: boolean; playbackStopped: boolean }>;
  pause(signal: AbortSignal): Promise<{ processingPaused: boolean; microphoneStopped: boolean; playbackStopped: boolean }>;
  resume(signal: AbortSignal): Promise<VoiceReady>;
  end(signal: AbortSignal): Promise<{ ended: boolean }>;
  close(): void;
}
export interface CustomerVoiceAdapter {
  /** Must authorize one claim, acquire mic on this user gesture, bind one session,
   * and resolve only after media AND worker readiness. Retain ambiguous-operation
   * receipts. Never use staff credentials or silently create a replacement. */
  open(claimId: string, signal: AbortSignal, onEvent: (event: unknown) => void): Promise<CustomerVoiceConnection>;
}

const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const identity = (value: unknown): value is string => typeof value === "string" && value.length > 0 && value.length <= 128;
const revision = (value: unknown): value is number => typeof value === "number" && Number.isSafeInteger(value) && value >= 1;
const record = (value: unknown): value is Record<string, unknown> => !!value && typeof value === "object" && !Array.isArray(value);

export function parseConversationEvent(value: unknown): ConversationEvent | null {
  if (!record(value) || typeof value.sessionId !== "string" || !uuid.test(value.sessionId) || !identity(value.connectionId) || !revision(value.sequence)) return null;
  switch (value.kind) {
    case "thinking": if (!identity(value.responseId)) return null; break;
    case "playback": if (!identity(value.responseId) || typeof value.active !== "boolean") return null; break;
    case "microphone": if (typeof value.active !== "boolean") return null; break;
    case "disconnected": break;
    case "error": if (!identity(value.code)) return null; break;
    case "transcript": {
      const line = value.line;
      if (!record(line) || !identity(line.id) || !revision(line.revision) || (line.speaker !== "customer" && line.speaker !== "assistant") || typeof line.text !== "string" || line.text.length > 8000 || typeof line.final !== "boolean") return null;
      if (line.speaker === "assistant" && !identity(value.responseId)) return null;
      break;
    }
    default: return null;
  }
  return value as ConversationEvent;
}

export class ConversationError extends Error {
  code: string;
  retryStartSafe: boolean;
  constructor(code: string, retryStartSafe = false) { super(code); this.code = code; this.retryStartSafe = retryStartSafe; }
}
export function conversationError(error: unknown): string {
  const code = error instanceof ConversationError ? error.code : error instanceof Error ? error.name : "";
  switch (code) {
    case "NotAllowedError": case "permission_denied": return "Microphone access was denied. Allow access in your browser, then try again.";
    case "NotFoundError": case "no_microphone": return "No microphone was found. Connect a microphone, then try again.";
    case "NotReadableError": case "device_removed": return "Your microphone is unavailable or was disconnected. Check your device before reconnecting.";
    case "unsupported": return "Voice is unavailable in this browser. Use a supported browser with microphone access, or continue with the claim form.";
    case "authorization": case "expired": return "Your claim access is unavailable or expired. Request a new secure link from your claims operator.";
    case "owned_elsewhere": return "This conversation is active elsewhere. Return to that browser or ask your claims operator for help.";
    case "TimeoutError": case "timeout": return "The voice connection timed out. Its server status may be unknown. Reconnect only to this existing conversation.";
    case "playback": return "Sound could not play. Allow browser audio, check your speakers, then reconnect to this conversation.";
    case "worker_unavailable": case "unavailable": return "The voice assistant is unavailable. Try again later or continue with the claim form.";
    case "network": return "The voice connection was lost. Your saved claim is unchanged. Reconnect to this conversation when your network is ready.";
    case "control_unacknowledged": return "The assistant did not confirm the requested control. Your microphone and local audio are off; the server session status is uncertain.";
    case "start_cancelled": return "Connection cancelled. Local audio is off. The server outcome may be unknown; ask your claims operator to check before starting another conversation.";
    default: return "The voice interaction could not continue. Your microphone and local audio are off. Continue with the saved form or ask your claims operator for help.";
  }
}
export function initialConversationState(): ConversationState {
  return { phase: "ready", sessionId: null, connectionId: null, microphoneActive: false, playbackActive: false, responseId: null, transcript: [], error: "", sequence: 0, retryStartAllowed: false };
}
export function conversationIsActive(state: ConversationState): boolean {
  // An unacknowledged end/error may still have a server session. Keep review
  // confirmation gated until an acknowledged pause or end.
  return state.phase !== "ready" && state.phase !== "paused" && state.phase !== "ended" && !(state.phase === "error" && !state.sessionId && state.retryStartAllowed);
}

/** Bounded, user-driven lifecycle. The adapter owns WebRTC and server controls;
 * this controller never claims a pause, connection or cancellation on UI intent. */
export function createClaimConversation(claimId: string, adapter?: CustomerVoiceAdapter, timeoutMs = 20_000) {
  let state = initialConversationState();
  const listeners = new Set<() => void>();
  let connection: CustomerVoiceConnection | null = null;
  let operation: AbortController | null = null;
  let lifetime = 0;
  let disposed = false;
  const cancelled = new Set<string>();
  const update = (patch: Partial<ConversationState>) => { state = { ...state, ...patch }; listeners.forEach((listener) => listener()); };
  const quiet = () => {
    try { connection?.stopLocalMedia(); update({ microphoneActive: false, playbackActive: false }); return true; }
    catch { update({ phase: "error", error: "Local audio could not be stopped reliably. Close this page to release the microphone, then contact your claims operator." }); return false; }
  };
  const fail = (error: unknown) => { if (quiet()) update({ phase: "error", error: conversationError(error), retryStartAllowed: !state.sessionId && error instanceof ConversationError && error.retryStartSafe }); };
  const validReady = (ready: VoiceReady, expectedSession?: string) => uuid.test(ready.sessionId) && identity(ready.connectionId) && ready.transportReady === true && ready.workerReady === true && ready.microphoneActive === true && (!expectedSession || ready.sessionId === expectedSession);

  async function perform<T>(work: (signal: AbortSignal) => Promise<T>, accept: (result: T) => void) {
    if (operation || disposed) return;
    const abort = new AbortController(); operation = abort;
    let timer: ReturnType<typeof setTimeout> | undefined;
    try {
      const deadline = new Promise<never>((_, reject) => {
        timer = setTimeout(() => { abort.abort(); reject(new ConversationError("timeout")); }, timeoutMs);
      });
      const aborted = new Promise<never>((_, reject) => {
        abort.signal.addEventListener("abort", () => reject(new ConversationError("timeout")), { once: true });
      });
      const result = await Promise.race([work(abort.signal), deadline, aborted]);
      if (!disposed && operation === abort && !abort.signal.aborted) accept(result);
    } catch (error) { if (!disposed && operation === abort) fail(error); }
    finally { if (timer) clearTimeout(timer); if (operation === abort) operation = null; }
  }

  function receive(value: unknown, generation: number) {
    if (disposed || generation !== lifetime || !connection) return;
    const event = parseConversationEvent(value);
    if (!event || event.sessionId !== state.sessionId || event.connectionId !== state.connectionId || event.sequence <= state.sequence || ["ready", "connecting", "reconnecting", "paused", "pausing", "ending", "ended", "error"].includes(state.phase)) return;
    update({ sequence: event.sequence });
    if (event.kind === "error") { fail(new ConversationError(event.code)); return; }
    if (event.kind === "disconnected") { fail(new ConversationError("network")); return; }
    if (event.kind === "microphone") {
      if (!event.active) fail(new ConversationError("device_removed"));
      return;
    }
    if ("responseId" in event && event.responseId && cancelled.has(event.responseId)) return;
    if (event.kind === "transcript") {
      const previous = state.transcript.find((line) => line.id === event.line.id);
      if (previous && (event.line.speaker !== previous.speaker || event.line.revision <= previous.revision || previous.final && !event.line.final)) return;
      const nextLine = { ...event.line };
      const transcript = previous ? state.transcript.map((line) => line.id === nextLine.id ? nextLine : line) : [...state.transcript, nextLine].slice(-100);
      update({ transcript }); return;
    }
    if (state.phase === "interrupting") return;
    // A previous response can finish after the next response has already begun.
    if (event.kind === "playback" && !event.active && event.responseId !== state.responseId) return;
    if (event.kind === "thinking") update({ phase: "thinking", responseId: event.responseId, playbackActive: false });
    if (event.kind === "playback") update({ phase: event.active ? "speaking" : "listening", responseId: event.active ? event.responseId : null, playbackActive: event.active });
  }

  return {
    getSnapshot: () => state,
    subscribe(listener: () => void) { listeners.add(listener); return () => { listeners.delete(listener); }; },
    async start() {
      if (!adapter || disposed || operation || (state.phase !== "ready" && !state.retryStartAllowed) || state.sessionId) return;
      update({ phase: "connecting", error: "", retryStartAllowed: false });
      const generation = ++lifetime;
      const earlyEvents: ConversationEvent[] = [];
      await perform(async (signal) => {
        const opened = await adapter.open(claimId, signal, (event) => {
          if (!connection && !disposed && generation === lifetime && !signal.aborted) {
            const parsed = parseConversationEvent(event);
            if (parsed && earlyEvents.length < 100) earlyEvents.push(parsed.kind === "transcript" ? { ...parsed, line: { ...parsed.line } } : { ...parsed });
          } else receive(event, generation);
        });
        if (disposed || signal.aborted || generation !== lifetime) { try { opened.stopLocalMedia(); } finally { opened.close(); } throw new ConversationError("timeout"); }
        connection = opened;
        if (uuid.test(opened.ready.sessionId)) update({ sessionId: opened.ready.sessionId, connectionId: opened.ready.connectionId });
        if (!validReady(opened.ready)) throw new ConversationError("worker_unavailable");
        return opened.ready;
      }, (ready) => {
        update({ phase: "listening", sessionId: ready.sessionId, connectionId: ready.connectionId, microphoneActive: true, playbackActive: false });
        earlyEvents.forEach((event) => receive(event, generation));
        earlyEvents.length = 0;
      });
    },
    async interrupt() {
      if (!connection || operation || !["thinking", "speaking"].includes(state.phase)) return;
      if (state.responseId) cancelled.add(state.responseId);
      try { connection.stopPlayback(); } catch { fail(new ConversationError("playback")); return; }
      update({ phase: "interrupting", playbackActive: false, error: "" });
      await perform((signal) => connection!.interrupt(signal), (ack) => {
        if (ack.cancelled !== true || ack.playbackStopped !== true) throw new ConversationError("control_unacknowledged");
        update({ phase: "listening", responseId: null });
      });
    },
    async pause() {
      if (!connection || operation || !["listening", "thinking", "speaking"].includes(state.phase)) return;
      if (state.responseId) cancelled.add(state.responseId);
      if (!quiet()) return;
      update({ phase: "pausing", error: "" });
      await perform((signal) => connection!.pause(signal), (ack) => {
        if (ack.processingPaused !== true || ack.microphoneStopped !== true || ack.playbackStopped !== true) throw new ConversationError("control_unacknowledged");
        update({ phase: "paused", responseId: null });
      });
    },
    async resume() {
      if (!connection || !state.sessionId || operation || !["paused", "error"].includes(state.phase)) return;
      const sessionId = state.sessionId;
      const owned = connection;
      if (!quiet()) return;
      update({ phase: "reconnecting", error: "" });
      await perform(async (signal) => {
        const ready = await owned.resume(signal);
        if (disposed || signal.aborted || connection !== owned) { owned.stopLocalMedia(); throw new ConversationError("timeout"); }
        return ready;
      }, (ready) => {
        if (!validReady(ready, sessionId)) throw new ConversationError("control_unacknowledged");
        update({ phase: "listening", connectionId: ready.connectionId, sequence: ready.connectionId === state.connectionId ? state.sequence : 0, microphoneActive: true, responseId: null });
      });
    },
    async end() {
      if (disposed || state.phase === "ended" || state.phase === "ending") return;
      if (!connection) {
        if (operation) { operation.abort(); operation = null; lifetime += 1; fail(new ConversationError("start_cancelled")); }
        return;
      }
      // End may supersede a pending start/control. Its late completion is ignored.
      operation?.abort(); operation = null;
      if (!quiet()) return;
      update({ phase: "ending", error: "" });
      await perform((signal) => connection!.end(signal), (ack) => {
        if (ack.ended !== true) throw new ConversationError("control_unacknowledged");
        connection!.close(); connection = null;
        update({ phase: "ended", responseId: null });
      });
    },
    dispose() {
      disposed = true; lifetime += 1; operation?.abort(); operation = null;
      listeners.clear(); quiet(); try { connection?.close(); } catch { /* Page cleanup is best effort; server expiry must enforce ownership. */ } connection = null;
      state = initialConversationState();
    },
  };
}
