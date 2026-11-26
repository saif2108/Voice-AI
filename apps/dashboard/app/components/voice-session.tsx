"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { AlertCircle, Loader2, Mic, MicOff, Volume2 } from "lucide-react";
import type { Room as LiveKitRoom, RemoteTrack } from "livekit-client";
import { API_BASE_URL, getProjectId, responseError } from "../lib/api";
import { armVoiceTurnWatchdog } from "../lib/voice-watchdog";
import { ClaimError, claimResponse } from "../lib/claims";

type VoicePhase = "idle" | "connecting" | "listening" | "transcribing" | "processing" | "speaking" | "disconnecting" | "error";
type VoiceToken = { url: string; room_name: string; identity: string; token: string; session_id?: string };
type CaptureProcessing = { echoCancellation?: boolean; noiseSuppression?: boolean; autoGainControl?: boolean };

function processingLabel(value: boolean | undefined): string {
  return value === true ? "on" : value === false ? "off" : "not reported";
}
type RuntimeNotice = { type: string; session_id: string; turn_id?: string; sequence?: string; assignment_generation?: string; text?: string; code?: string; retryable?: boolean; failure_category?: string; retry_after_seconds?: number; output_generation?: string; connection_id?: string; participant_identity?: string; ack_id?: string; observation?: string };

const labels: Record<VoicePhase, string> = {
  idle: "Microphone off",
  connecting: "Connecting to the voice agent…",
  listening: "Listening — speak naturally",
  transcribing: "Speech detected — transcribing…",
  processing: "Agent is thinking…",
  speaking: "Agent is speaking…",
  disconnecting: "Stopping voice…",
  error: "Voice disconnected",
};

function microphoneError(error: unknown): string {
  const name = typeof error === "object" && error !== null && "name" in error
    && typeof error.name === "string" ? error.name : "";
  if (name === "TimeoutError") {
    return "Microphone permission did not complete. Check the browser prompt and try again.";
  }
  if (name === "NotAllowedError" || name === "PermissionDeniedError") {
    return "Microphone access was denied. Allow it in your browser and try again.";
  }
  if (name === "NotFoundError" || name === "DevicesNotFoundError") {
    return "No microphone was found. Connect one and try again.";
  }
  if (!window.isSecureContext || !navigator.mediaDevices) {
    return "Voice requires a secure browser context and microphone support.";
  }
  return "The microphone could not start. Check its browser and system permissions.";
}

function runtimeError(code: string | undefined, retryable?: boolean, retryAfter?: number): string {
  if (code === "paused") return "The conversation is paused. Your saved information is available; resume only while the test window remains open.";
  if (code === "connection_replaced") return "This conversation moved to another connection. This microphone has stopped.";
  if (code === "access_revoked") return "Customer access ended. Request a fresh secure link from your claims operator.";
  if (code === "ended" || code === "disabled") return "This voice session has ended. Your saved claim remains available.";
  const category = code?.replace(/^(llm|stt|tts|turn)_/, "");
  if (category === "tool_use_failed") return "The language model could not complete its tool request. Voice has stopped; your saved claim and conversation remain available. No claim update was applied for this turn.";
  if (category === "invalid_tool_call") return "The language model returned an incomplete tool request. Voice has stopped; your saved claim and conversation remain available. No claim update was applied for this turn.";
  if (category === "output_limit") return "The agent reached its response limit before completing an answer. Voice has stopped. Ask your claims operator to review the agent's output budget; your saved information is unchanged.";
  if (category === "empty_response" || category === "incomplete_stream") return "The agent did not return a complete answer. Voice has stopped; your saved claim and conversation remain available. Ask your claims operator to review the session.";
  if (category === "session_start_rate") return `Speech session start limit reached. That input was not transcribed. Wait ${typeof retryAfter === "number" && Number.isFinite(retryAfter) ? Math.max(1, Math.ceil(retryAfter)) + " seconds" : "at least a minute"} before speaking again.`;
  if (category === "concurrent_capacity") return "Speech provider concurrent capacity reached. Stop other voice sessions and wait before reconnecting.";
  if (category === "cleanup_unknown") return "The previous speech connection has not finished closing. Stop voice and wait before reconnecting.";
  if (category === "auth") return "The agent provider could not authenticate. Check its configuration.";
  if (category === "rate_limit") return `The agent provider is rate limited. ${typeof retryAfter === "number" && Number.isFinite(retryAfter) ? `Wait ${Math.max(1, Math.ceil(retryAfter))} seconds` : "Wait for the provider limit to reset"} before another answer. Your conversation remains connected; no answer is automatically replayed.`;
  if (category === "timeout") return "The agent provider timed out. Try again.";
  if (category === "invalid_request" || category === "invalid_configuration") return "The provider rejected the voice configuration. Check the published version before trying again.";
  if (category === "network") return "The provider connection failed. Check network connectivity, then reconnect voice.";
  if (category === "overload" || category === "provider_failure") return "The voice provider is temporarily unavailable. Wait before trying again.";
  if (code?.includes("uncertain")) return "The operation outcome is uncertain. Review the current claim and session before repeating an action.";
  if (code === "knowledge_unavailable") return "Required knowledge is unavailable. No grounded answer was generated.";
  return retryable === false
    ? "The voice turn stopped. Check the session details and configuration before trying again."
    : "The voice agent could not complete that turn. Try again.";
}

export default function VoiceSession({
  sessionId,
  onConversationChanged,
  onSessionChanged,
  onActiveChanged,
  canStart,
  customerClaimId,
  onEnded,
}: {
  sessionId: string;
  onConversationChanged: () => void;
  onSessionChanged?: () => void;
  onActiveChanged?: (active: boolean) => void;
  canStart?: () => boolean;
  customerClaimId?: string;
  onEnded?: () => void;
}) {
  const [phase, setPhase] = useState<VoicePhase>("idle");
  const [listeningHint, setListeningHint] = useState("");
  const [error, setError] = useState("");
  const [transcript, setTranscript] = useState("");
  const [playbackBlocked, setPlaybackBlocked] = useState(false);
  const [captureProcessing, setCaptureProcessing] = useState<CaptureProcessing | null>(null);
  const connectionRef = useRef<{ base: string; room: string } | null>(null);
  const [started, setStarted] = useState(!!sessionId);
  const [ended, setEnded] = useState(false);
  const [voiceUnavailable, setVoiceUnavailable] = useState(false);
  const voiceFetch = useCallback((url: string, init?: RequestInit) => {
    if (!customerClaimId) return fetch(url, init);
    return claimResponse(url, { ...init, headers: { ...init?.headers, "X-Claim-Context": customerClaimId } }, true);
  }, [customerClaimId]);
  const pendingConnectionId = useRef<string | null>(null);
  const starting = useRef(false);
  const pendingEndRoom = useRef<string | null | undefined>(undefined);
  const [endingPending, setEndingPending] = useState(false);
  const roomRef = useRef<LiveKitRoom | null>(null);
  const audioElements = useRef<Set<HTMLMediaElement>>(new Set());
  const playbackReady = useRef(false);
  const generation = useRef(0);
  const workerTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const mounted = useRef(true);
  const onConversationChangedRef = useRef(onConversationChanged);
  const onSessionChangedRef = useRef(onSessionChanged);
  const sessionStatusTimer = useRef<ReturnType<typeof setInterval> | null>(null);
  const turnTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  async function playAttachedAudio(element: HTMLMediaElement, room: LiveKitRoom, attempt: number) {
    await element.play();
    if (generation.current === attempt && roomRef.current === room && mounted.current && audioElements.current.has(element)) {
      playbackReady.current = true;
    } else {
      element.pause();
      element.remove();
    }
  }

  const active = phase !== "idle" && phase !== "error";
  useEffect(() => { onActiveChanged?.(active); }, [active, onActiveChanged]);

  const clearTurnTimer = useCallback(() => {
    if (turnTimer.current) clearTimeout(turnTimer.current);
    turnTimer.current = null;
  }, []);
  useEffect(() => {
    if (phase === "listening" || phase === "idle" || phase === "error") clearTurnTimer();
    if (phase !== "listening") return;
    const timer = setTimeout(() => setListeningHint("No speech detected yet. Check your selected microphone, speak near it, or stop and reconnect."), 30_000);
    return () => clearTimeout(timer);
  }, [phase, clearTurnTimer]);

  useEffect(() => { onConversationChangedRef.current = onConversationChanged; }, [onConversationChanged]);
  useEffect(() => { onSessionChangedRef.current = onSessionChanged; }, [onSessionChanged]);

  const clearWorkerTimer = useCallback(() => {
    if (workerTimer.current) clearTimeout(workerTimer.current);
    workerTimer.current = null;
  }, []);

  const clearSessionStatusTimer = useCallback(() => {
    if (sessionStatusTimer.current) clearInterval(sessionStatusTimer.current);
    sessionStatusTimer.current = null;
  }, []);

  const disconnect = useCallback(async (stopServer = true) => {
    generation.current += 1;
    clearWorkerTimer();
    clearTurnTimer();
    clearSessionStatusTimer();
    const room = roomRef.current;
    roomRef.current = null;
    const connection = connectionRef.current;
    connectionRef.current = null;
    if (room) {
      room.removeAllListeners();
      try {
        await room.localParticipant.setMicrophoneEnabled(false);
      } catch {
        // Disconnect still releases local tracks if the microphone never started.
      }
      room.localParticipant.audioTrackPublications.forEach((publication) => publication.track?.stop());
      await room.disconnect().catch(() => { /* Local tracks were explicitly stopped above. */ });
    }
    for (const element of audioElements.current) {
      element.pause();
      element.remove();
    }
    audioElements.current.clear();
    playbackReady.current = false;
    if (connection && stopServer) {
      pendingConnectionId.current = null;
      // This is connection-scoped: an old cleanup cannot stop a newer attempt.
      await voiceFetch(`${connection.base}/voice-stop`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ room_name: connection.room }), signal: AbortSignal.timeout(10_000),
      }).catch(() => { /* Worker lease/idle recovery remains authoritative if offline. */ });
    }
  }, [clearSessionStatusTimer, clearWorkerTimer, clearTurnTimer, voiceFetch]);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      void disconnect();
    };
  }, [disconnect]);

  async function stop() {
    setPhase("disconnecting");
    await disconnect();
    onSessionChangedRef.current?.();
    onConversationChangedRef.current();
    if (mounted.current) setPhase("idle");
  }

  async function endIntake() {
    if (!customerClaimId || ended || phase === "connecting" || phase === "disconnecting") return;
    const room = pendingEndRoom.current === undefined ? connectionRef.current?.room ?? null : pendingEndRoom.current;
    pendingEndRoom.current = room;
    setEndingPending(true);
    try {
      setPhase("disconnecting");
      await disconnect(false);
      const response = await voiceFetch("/v1/customer/claim/voice-end", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ room_name: room }),
      });
      const result: { state?: string } = await response.json();
      if (result.state === "settling") {
        const deadline = Date.now() + 30_000;
        let settled = false;
        while (mounted.current && Date.now() < deadline) {
          const check = await voiceFetch("/v1/customer/claim/voice", { signal: AbortSignal.timeout(5_000) });
          const current: { settled?: boolean } = await check.json();
          if (current.settled === true) { settled = true; break; }
          await new Promise((resolve) => setTimeout(resolve, 3_000));
        }
        if (!mounted.current) return;
        if (!settled) throw new Error("The microphone is off, but the voice worker is still stopping. Retry End before submitting.");
      } else if (result.state !== "review") {
        throw new Error("The conversation end result is unknown. Retry End to check the saved state.");
      }
      if (!mounted.current) return;
      setEnded(true);
      setEndingPending(false);
      pendingEndRoom.current = undefined;
      setPhase("idle");
      onEnded?.();
      onConversationChangedRef.current();
    } catch (caught) {
      if (!mounted.current) return;
      setPhase("error");
      setError(caught instanceof Error ? caught.message : "Could not end the conversation. Your saved claim is preserved.");
    }
  }

  async function start() {
    if (canStart?.() === false) return;
    if ((!sessionId && !customerClaimId) || ended || voiceUnavailable || endingPending || starting.current || roomRef.current || phase === "connecting" || phase === "disconnecting") return;
    starting.current = true;
    setPhase("connecting");
    setError("");
    setTranscript("");
    setListeningHint("");
    setPlaybackBlocked(false);
    setCaptureProcessing(null);
    const attempt = ++generation.current;
    const connectionId = pendingConnectionId.current ?? crypto.randomUUID();
    pendingConnectionId.current = connectionId;
    let stage: "token" | "connect" | "microphone" = "token";
    workerTimer.current = setTimeout(() => {
      if (generation.current !== attempt) return;
      setError("Voice startup timed out. Check that the runtime worker service is running and can connect to LiveKit.");
      void disconnect().then(() => { if (mounted.current) setPhase("error"); });
    }, 60_000);
    try {
      const projectId = getProjectId();
      if (!customerClaimId && !projectId) throw new Error("No project is selected. Sign in again to continue.");
      const base = customerClaimId ? "/v1/customer/claim" : `${API_BASE_URL}/v1/projects/${projectId}/sessions/${sessionId}`;
      const response = await voiceFetch(
        `${base}/voice-token`,
        { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ connection_id: connectionId }), signal: AbortSignal.timeout(15_000) },
      );
      if (!response.ok) {
        const issue = await response.clone().json().catch(() => null);
        if (issue?.code === "voice_connection_expired") pendingConnectionId.current = null;
        if (issue?.code === "approval_closed") {
          setVoiceUnavailable(true);
          const reason = issue.reason;
          throw new Error(reason === "provider_or_worker_error"
            ? "The voice test stopped after a worker or provider failure. Your saved conversation is available below; another attempt requires authorization."
            : reason === "expired" ? "The five-minute voice test window has ended. Your saved conversation is available below."
            : reason === "unarmed" ? "This voice test has not been authorized. Ask your operator to arm it before starting."
            : "This voice test is closed. Your saved conversation is available below.");
        }
        throw await responseError(response);
      }
      const credentials: VoiceToken = await response.json();
      const runtimeSessionId = credentials.session_id ?? sessionId;
      setStarted(true);
      onSessionChangedRef.current?.();
      if (generation.current !== attempt) {
        // A token response can arrive after unmount/Stop. Release only its own room.
        await voiceFetch(`${base}/voice-stop`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ room_name: credentials.room_name }), signal: AbortSignal.timeout(10_000),
        }).catch(() => {});
        return;
      }
      connectionRef.current = { base, room: credentials.room_name };
      const { Room, RoomEvent, Track } = await import("livekit-client");
      if (generation.current !== attempt) return;
      const room = new Room();
      roomRef.current = room;
      let workerPresent = false;
      let admissionError = "";
      let microphoneReady = false;
      let currentTurn = "";
      let lastSequence = 0;
      let lastAssignment = 0;
      const watchTurn = (stage: string, milliseconds: number) => {
        clearTurnTimer();
        turnTimer.current = armVoiceTurnWatchdog(
          stage, milliseconds, () => generation.current === attempt && mounted.current, setError,
        );
      };

      const ready = () => {
        if (generation.current === attempt && workerPresent && microphoneReady) {
          clearWorkerTimer();
          setPhase("listening");
        }
      };
      const handleWorker = (identity: string) => {
        if (identity.startsWith("xymphony-worker-")) {
          if (!workerPresent) { lastSequence = 0; currentTurn = ""; admissionError = ""; }
          workerPresent = true;
          ready();
        }
      };
      room.on(RoomEvent.ParticipantConnected, (participant) => handleWorker(participant.identity));
      room.on(RoomEvent.ParticipantDisconnected, (participant) => {
        if (participant.identity.startsWith("xymphony-worker-") && generation.current === attempt) {
          workerPresent = false;
          setPhase("connecting");
          clearWorkerTimer();
          workerTimer.current = setTimeout(() => {
            if (generation.current !== attempt || workerPresent) return;
            setError(admissionError || "The voice worker did not reconnect. Start voice again.");
            void disconnect().then(() => { if (mounted.current) setPhase("error"); });
          }, 10_000);
        }
      });
      room.on(RoomEvent.TrackSubscribed, (track, _publication, participant) => {
        if (generation.current !== attempt || roomRef.current !== room) return;
        if (track.kind !== Track.Kind.Audio || !participant.identity.startsWith("xymphony-worker-")) return;
        handleWorker(participant.identity);
        const element = (track as RemoteTrack).attach() as HTMLMediaElement;
        element.autoplay = true;
        element.setAttribute("playsinline", "true");
        element.className = "sr-only";
        document.body.appendChild(element);
        audioElements.current.add(element);
        void playAttachedAudio(element, room, attempt).catch(() => {
          if (generation.current === attempt) setPlaybackBlocked(true);
        });
      });
      room.on(RoomEvent.TrackUnsubscribed, (track) => {
        for (const element of track.detach()) {
          audioElements.current.delete(element as HTMLMediaElement);
          element.remove();
        }
        if (audioElements.current.size === 0) playbackReady.current = false;
      });
      room.on(RoomEvent.DataReceived, (data, participant, _kind, topic) => {
        if (topic !== "xymphony.runtime" || generation.current !== attempt || !participant?.identity.startsWith("xymphony-worker-")) return;
        try {
          const notice = JSON.parse(new TextDecoder().decode(data)) as RuntimeNotice;
          if (notice.session_id !== runtimeSessionId) return;
          const assignment = Number(notice.assignment_generation);
          if (Number.isFinite(assignment)) {
            if (assignment < lastAssignment) return;
            if (assignment > lastAssignment) { lastSequence = 0; currentTurn = ""; lastAssignment = assignment; }
          }
          const sequence = Number(notice.sequence);
          if (Number.isFinite(sequence) && sequence <= lastSequence) return;
          if (Number.isFinite(sequence)) lastSequence = sequence;
          if (notice.type === "UserSpeechStarted") currentTurn = notice.turn_id ?? "";
          if (notice.turn_id && currentTurn && notice.turn_id !== currentTurn) return;
          if (notice.type === "WorkerAudioQueueDrained") { admissionError = ""; clearTurnTimer(); setPhase("listening"); onConversationChangedRef.current(); }
          if (notice.type === "BrowserPlaybackAcknowledgementRequested") {
            if (data.byteLength > 4096 || !Number.isFinite(assignment) || assignment !== lastAssignment || notice.connection_id !== credentials.room_name || notice.participant_identity !== credentials.identity
              || !notice.turn_id || notice.turn_id !== currentTurn || notice.output_generation !== currentTurn
              || !notice.ack_id || notice.observation !== "audio_element_playing" || !playbackReady.current || !room.canPlaybackAudio) return;
            const playing = [...audioElements.current].some(element => !element.paused && !element.muted && element.volume > 0 && element.readyState >= 2);
            if (playing) void room.localParticipant.publishData(new TextEncoder().encode(JSON.stringify({ ...notice, type: "BrowserPlaybackAcknowledged" })), {
              reliable: true, topic: "xymphony.playback", destinationIdentities: [participant.identity],
            }).catch(() => { /* Evidence delivery failure never implies playback success. */ });
          }
          if (notice.type === "UserSpeechEnded") { setPhase("processing"); watchTurn("response", 90_000); }
          if (notice.type === "UserSpeechStarted") { setError(""); setListeningHint(""); setPhase("transcribing"); watchTurn("transcription", 80_000); }
          if (notice.type === "TranscriptFrame" && notice.text) setTranscript(notice.text);
          if (notice.type === "LLMResponse" && !customerClaimId) onConversationChangedRef.current();
          if (notice.type === "TTSChunk") { setPhase(current => current === "speaking" && playbackReady.current && room.canPlaybackAudio ? current : "processing"); watchTurn("playback", 120_000); }
          if (notice.type === "Error") {
            if (customerClaimId) onConversationChangedRef.current();
            clearTurnTimer();
            if (notice.code === "audio_ingestion_failed") {
              void stop().then(() => {
                if (mounted.current) {
                  setError("Microphone audio processing stopped. Start voice again to reconnect.");
                  setPhase("error");
                }
              });
              return;
            }
            const category = notice.failure_category ?? notice.code;
            const message = runtimeError(category, notice.retryable, notice.retry_after_seconds);
            if (notice.code === "voice_session_stopped" && category === "paused") {
              setPhase("disconnecting");
              void disconnect().then(() => {
                if (mounted.current) { setError(message); setPhase("idle"); }
              });
              return;
            }
            if (category === "session_start_rate" || category === "concurrent_capacity") {
              admissionError = message;
            }
            setError(message);
            if (notice.retryable === false) {
              setVoiceUnavailable(true);
              setPhase("disconnecting");
              void disconnect().then(() => {
                if (mounted.current) { setError(message); setPhase("error"); }
              });
              return;
            }
            setPhase("listening");
          }
        } catch {
          // Ignore malformed room data; it is never used as application state.
        }
      });
      room.on(RoomEvent.ActiveSpeakersChanged, (speakers) => {
        if (generation.current !== attempt || !microphoneReady || !workerPresent) return;
        if (playbackReady.current && room.canPlaybackAudio && speakers.some((speaker) => speaker.identity.startsWith("xymphony-worker-"))) {
          setPhase("speaking");
        } else if (speakers.length === 0) {
          setPhase((current) => current === "speaking" ? "listening" : current);
        }
      });
      room.on(RoomEvent.Disconnected, () => {
        if (generation.current === attempt && mounted.current) {
          setError("Voice connection ended. Start voice again to reconnect.");
          void disconnect().then(() => { if (mounted.current) setPhase("error"); });
        }
      });
      room.on(RoomEvent.Reconnecting, () => {
        if (generation.current !== attempt) return;
        setPhase("connecting");
        clearWorkerTimer();
        workerTimer.current = setTimeout(() => {
          if (generation.current !== attempt) return;
          setError("LiveKit reconnection timed out. Check your network and start voice again.");
          void disconnect().then(() => { if (mounted.current) setPhase("error"); });
        }, 30_000);
      });
      room.on(RoomEvent.Reconnected, () => ready());
      room.on(RoomEvent.AudioPlaybackStatusChanged, () => {
        if (generation.current === attempt) setPlaybackBlocked(!room.canPlaybackAudio);
      });
      const microphoneLost = () => {
        if (generation.current !== attempt || roomRef.current !== room) return;
        setError("Microphone disconnected. Reconnect your device, then try voice again.");
        void disconnect().then(() => { if (mounted.current) setPhase("error"); });
      };
      room.on(RoomEvent.MediaDevicesError, microphoneLost);
      room.on(RoomEvent.LocalTrackUnpublished, (publication) => {
        if (publication.source === Track.Source.Microphone) microphoneLost();
      });
      room.on(RoomEvent.LocalTrackPublished, (publication) => {
        if (publication.source === Track.Source.Microphone) {
          publication.track?.mediaStreamTrack.addEventListener("ended", microphoneLost, { once: true });
        }
      });

      stage = "connect";
      await room.connect(credentials.url, credentials.token, {
        websocketTimeout: 15_000, peerConnectionTimeout: 20_000,
      });
      if (generation.current !== attempt) { await room.disconnect(); return; }
      room.remoteParticipants.forEach((participant) => handleWorker(participant.identity));
      let polling = false;
      sessionStatusTimer.current = setInterval(() => {
        if (generation.current !== attempt || polling) return;
        polling = true;
        void voiceFetch(customerClaimId ? `${base}/voice` : base, { signal: AbortSignal.timeout(5_000) })
          .then(async (statusResponse) => {
            if (!statusResponse.ok || generation.current !== attempt) return;
            const session: { status?: string; error_code?: string } = await statusResponse.json();
            if (generation.current !== attempt || roomRef.current !== room) return;
            if (session.status !== "failed" && session.status !== "completed" && session.status !== "terminated" && session.status !== "paused") return;
            clearWorkerTimer();
            await disconnect();
            onSessionChangedRef.current?.();
            if (mounted.current) {
              setError(session.status === "failed"
                ? "The voice worker could not start. Check the published agent's provider credentials and model settings."
                : session.error_code === "voice_worker_failed" ? "The voice worker failed to start. Check the worker logs and provider configuration."
                : session.status === "paused" ? admissionError || "This session is paused. Start voice again to resume it." : "This session has ended. Create a new session to continue.");
              setPhase("error");
            }
          })
          .catch(() => {
            // Keep the room alive through transient status-check failures.
          }).finally(() => { polling = false; });
      }, customerClaimId ? 15_000 : 2_000);

      stage = "microphone";
      const microphone = room.localParticipant.setMicrophoneEnabled(true, {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      });
      void microphone.then(() => {
        if (generation.current !== attempt) {
          void room.localParticipant.setMicrophoneEnabled(false).catch(() => {});
        }
      }).catch(() => {});
      let microphoneTimer: ReturnType<typeof setTimeout> | undefined;
      const timeout = new Promise<never>((_resolve, reject) => {
        microphoneTimer = setTimeout(() => reject(new DOMException("Microphone permission timed out", "TimeoutError")), 30_000);
      });
      try {
        await Promise.race([microphone, timeout]);
      } finally {
        if (microphoneTimer) clearTimeout(microphoneTimer);
      }
      if (generation.current !== attempt) {
        await room.localParticipant.setMicrophoneEnabled(false);
        return;
      }
      microphoneReady = true;
      // Requested constraints are not proof of effective device processing.
      // Never retain device IDs, labels, audio or transcripts in these diagnostics.
      try {
        const track = room.localParticipant.getTrackPublication(Track.Source.Microphone)?.track;
        const settings = track?.mediaStreamTrack.getSettings();
        setCaptureProcessing({
          echoCancellation: typeof settings?.echoCancellation === "boolean" ? settings.echoCancellation : undefined,
          noiseSuppression: typeof settings?.noiseSuppression === "boolean" ? settings.noiseSuppression : undefined,
          autoGainControl: typeof settings?.autoGainControl === "boolean" ? settings.autoGainControl : undefined,
        });
      } catch {
        setCaptureProcessing({});
      }
      ready();
    } catch (caught) {
      if (generation.current !== attempt) return;
      if (caught instanceof ClaimError && (caught.code === "approval_closed" || caught.status === 401 || caught.retryable === false)) setVoiceUnavailable(true);
      if (typeof caught === "object" && caught !== null && "code" in caught && caught.code === "voice_connection_expired") pendingConnectionId.current = null;
      const message = caught instanceof ClaimError && caught.code === "approval_closed"
        ? caught.reason === "provider_or_worker_error"
          ? "The voice test stopped after a worker or provider failure. Your saved conversation is available; another attempt requires authorization."
          : caught.reason === "unarmed" ? "Voice is not armed. Your claim remains available; ask your operator to authorize voice."
          : caught.reason === "expired" ? "The authorized voice window has ended. Your saved conversation remains available."
          : "This voice test is closed. Your saved conversation remains available."
        : caught instanceof ClaimError && caught.status === 401
          ? "Customer access is unavailable. Open the authorized customer access page in this browser; voice has not started."
        : stage === "microphone"
        ? microphoneError(caught)
        : caught instanceof Error ? caught.message : "Voice could not connect.";
      await disconnect();
      if (mounted.current) {
        setError(message);
        setPhase("error");
      }
    } finally {
      starting.current = false;
    }
  }

  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-5 rounded-xl border bg-neutral-50 px-5 py-10 text-center">
      <div className={`flex h-20 w-20 items-center justify-center rounded-full border-2 ${active ? "border-neutral-900 bg-neutral-950 text-white" : "border-neutral-200 bg-white text-neutral-800"}`}>
        {phase === "speaking" ? <Volume2 className="h-8 w-8" /> : active ? <Mic className="h-8 w-8" /> : <MicOff className="h-8 w-8" />}
      </div>
      <div aria-live="polite">
        <p className="font-semibold text-neutral-900">{labels[phase]}</p>
        <p className="mt-1 text-sm text-neutral-500">
          {customerClaimId ? "Start Claim requests microphone access for this claim. Pause turns the microphone off; ending opens review and does not submit." : sessionId ? "Voice uses this session's published agent version and saves the conversation." : "Create or select a session to use voice."}
        </p>
      </div>
      {transcript && <p className="max-w-lg rounded-lg border bg-white px-4 py-3 text-sm text-neutral-700">You said: {transcript}</p>}
      {phase === "listening" && listeningHint && <p role="status" className="max-w-lg text-sm text-neutral-600">{listeningHint}</p>}
      {captureProcessing && <details className="max-w-lg text-sm text-neutral-600">
        <summary className="cursor-pointer">Microphone processing (last capture)</summary>
        <p>Echo cancellation: {processingLabel(captureProcessing.echoCancellation)}; noise suppression: {processingLabel(captureProcessing.noiseSuppression)}; automatic gain: {processingLabel(captureProcessing.autoGainControl)}.</p>
        <p>These are browser-reported settings, not proof that speaker feedback is removed.</p>
      </details>}
      {error && <p role="alert" className="flex max-w-lg items-center gap-2 text-sm text-red-700"><AlertCircle className="h-4 w-4 shrink-0" />{error}</p>}
      {playbackBlocked && active && <button type="button" className="rounded-lg border bg-white px-4 py-2" onClick={() => {
        const room = roomRef.current, attempt = generation.current;
        if (!room) return;
        void room.startAudio().then(async () => {
          await Promise.all([...audioElements.current].map((element) => playAttachedAudio(element, room, attempt)));
          if (generation.current === attempt && roomRef.current === room && mounted.current) setPlaybackBlocked(false);
        }).catch(() => { if (generation.current === attempt && roomRef.current === room && mounted.current) setError("Playback is still blocked. Allow audio in your browser and retry."); });
      }}>Enable audio playback</button>}
      {active ? (
        <button type="button" onClick={() => void stop()} disabled={phase === "disconnecting"} className="flex h-11 items-center gap-2 rounded-lg border border-neutral-300 bg-white px-5 text-sm font-medium text-neutral-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 disabled:opacity-50">
          {phase === "disconnecting" ? <Loader2 className="h-4 w-4 animate-spin" /> : <MicOff className="h-4 w-4" />}{customerClaimId ? "Pause conversation" : "Stop voice"}
        </button>
      ) : (
        <button type="button" onClick={() => void start()} disabled={ended || voiceUnavailable || endingPending || canStart?.() === false || (!sessionId && !customerClaimId)} className="flex h-11 items-center gap-2 rounded-lg bg-neutral-950 px-5 text-sm font-medium text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 disabled:opacity-50">
          <Mic className="h-4 w-4" />{ended ? "Conversation ended" : voiceUnavailable ? "Voice unavailable" : phase === "error" ? "Try voice again" : customerClaimId ? started ? "Resume conversation" : "Start Claim" : "Start voice"}
        </button>
      )}
      {customerClaimId && !ended && <button type="button" disabled={phase === "connecting" || phase === "disconnecting"} className="min-h-11 rounded border px-4 disabled:opacity-50" onClick={() => void endIntake()}>End conversation and review</button>}
    </div>
  );
}
