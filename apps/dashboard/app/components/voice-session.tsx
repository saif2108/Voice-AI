"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { AlertCircle, Loader2, Mic, MicOff, Volume2 } from "lucide-react";
import type { Room as LiveKitRoom, RemoteTrack } from "livekit-client";
import { API_BASE_URL, getProjectId, responseError } from "../lib/api";

type VoicePhase = "idle" | "connecting" | "listening" | "transcribing" | "processing" | "speaking" | "disconnecting" | "error";
type VoiceToken = { url: string; room_name: string; identity: string; token: string };
type RuntimeNotice = { type: string; session_id: string; text?: string; code?: string };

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
  const name = error instanceof Error ? error.name : "";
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

function runtimeError(code: string | undefined): string {
  if (code === "auth") return "The agent provider could not authenticate. Check its configuration.";
  if (code === "rate_limit") return "The agent provider is busy. Try again shortly.";
  if (code === "timeout") return "The agent provider timed out. Try again.";
  return "The voice agent could not complete that turn. Try again.";
}

export default function VoiceSession({
  sessionId,
  onConversationChanged,
  onSessionChanged,
  onActiveChanged,
}: {
  sessionId: string;
  onConversationChanged: () => void;
  onSessionChanged?: () => void;
  onActiveChanged?: (active: boolean) => void;
}) {
  const [phase, setPhase] = useState<VoicePhase>("idle");
  const [listeningHint, setListeningHint] = useState("");
  const [error, setError] = useState("");
  const [transcript, setTranscript] = useState("");
  const roomRef = useRef<LiveKitRoom | null>(null);
  const audioElements = useRef<Set<HTMLMediaElement>>(new Set());
  const generation = useRef(0);
  const workerTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const mounted = useRef(true);
  const onConversationChangedRef = useRef(onConversationChanged);
  const onSessionChangedRef = useRef(onSessionChanged);
  const sessionStatusTimer = useRef<ReturnType<typeof setInterval> | null>(null);
  const turnTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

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

  const disconnect = useCallback(async () => {
    generation.current += 1;
    clearWorkerTimer();
    clearTurnTimer();
    clearSessionStatusTimer();
    const room = roomRef.current;
    roomRef.current = null;
    if (room) {
      try {
        await room.localParticipant.setMicrophoneEnabled(false);
      } catch {
        // Disconnect still releases local tracks if the microphone never started.
      }
      await room.disconnect();
      room.removeAllListeners();
    }
    for (const element of audioElements.current) {
      element.pause();
      element.remove();
    }
    audioElements.current.clear();
  }, [clearSessionStatusTimer, clearWorkerTimer, clearTurnTimer]);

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
    try {
      const projectId = getProjectId();
      const response = await fetch(`${API_BASE_URL}/v1/projects/${projectId}/sessions/${sessionId}/stop`, {
        method: "POST", signal: AbortSignal.timeout(10_000),
      });
      if (!response.ok) throw await responseError(response);
      onSessionChangedRef.current?.();
    } catch (caught) {
      if (mounted.current) setError(caught instanceof Error ? caught.message : "Could not stop the voice worker.");
    }
    onConversationChangedRef.current();
    if (mounted.current) setPhase("idle");
  }

  async function start() {
    if (!sessionId || roomRef.current || phase === "connecting" || phase === "disconnecting") return;
    setPhase("connecting");
    setError("");
    setTranscript("");
    setListeningHint("");
    const attempt = ++generation.current;
    let stage: "token" | "connect" | "microphone" = "token";
    workerTimer.current = setTimeout(() => {
      if (generation.current !== attempt) return;
      setError("Voice startup timed out. Check that the runtime worker service is running and can connect to LiveKit.");
      void disconnect().then(() => { if (mounted.current) setPhase("error"); });
    }, 60_000);
    try {
      const projectId = getProjectId();
      if (!projectId) throw new Error("No project is selected. Sign in again to continue.");
      const response = await fetch(
        `${API_BASE_URL}/v1/projects/${projectId}/sessions/${sessionId}/voice-token`,
        { method: "POST", signal: AbortSignal.timeout(15_000) },
      );
      if (!response.ok) throw await responseError(response);
      const credentials: VoiceToken = await response.json();
      onSessionChangedRef.current?.();
      if (generation.current !== attempt) return;
      const { Room, RoomEvent, Track } = await import("livekit-client");
      const room = new Room();
      roomRef.current = room;
      let workerPresent = false;
      let microphoneReady = false;
      const watchTurn = (stage: string, milliseconds: number) => {
        clearTurnTimer();
        turnTimer.current = setTimeout(() => {
          if (generation.current !== attempt) return;
          void stop().then(() => {
            if (mounted.current) {
              setError(`Voice ${stage} timed out. Start voice again to reconnect; your saved conversation is retained.`);
              setPhase("error");
            }
          });
        }, milliseconds);
      };

      const ready = () => {
        if (generation.current === attempt && workerPresent && microphoneReady) {
          clearWorkerTimer();
          setPhase("listening");
        }
      };
      const handleWorker = (identity: string) => {
        if (identity.startsWith("xymphony-worker-")) {
          workerPresent = true;
          ready();
        }
      };
      room.on(RoomEvent.ParticipantConnected, (participant) => handleWorker(participant.identity));
      room.on(RoomEvent.ParticipantDisconnected, (participant) => {
        if (participant.identity.startsWith("xymphony-worker-") && generation.current === attempt) {
          workerPresent = false;
          setError("The voice worker disconnected. Start voice again to reconnect to this session.");
          onSessionChangedRef.current?.();
          void disconnect().then(() => { if (mounted.current) setPhase("error"); });
        }
      });
      room.on(RoomEvent.TrackSubscribed, (track, _publication, participant) => {
        if (track.kind !== Track.Kind.Audio || !participant.identity.startsWith("xymphony-worker-")) return;
        handleWorker(participant.identity);
        const element = (track as RemoteTrack).attach() as HTMLMediaElement;
        element.autoplay = true;
        element.setAttribute("playsinline", "true");
        element.className = "sr-only";
        document.body.appendChild(element);
        audioElements.current.add(element);
        void element.play().catch(() => {
          if (generation.current === attempt) setError("Audio playback was blocked. Use your browser's sound controls to allow audio.");
        });
      });
      room.on(RoomEvent.TrackUnsubscribed, (track) => {
        for (const element of track.detach()) {
          audioElements.current.delete(element as HTMLMediaElement);
          element.remove();
        }
      });
      room.on(RoomEvent.DataReceived, (data, participant, _kind, topic) => {
        if (topic !== "xymphony.runtime" || generation.current !== attempt || !participant?.identity.startsWith("xymphony-worker-")) return;
        try {
          const notice = JSON.parse(new TextDecoder().decode(data)) as RuntimeNotice;
          if (notice.session_id !== sessionId) return;
          if (notice.type === "UserSpeechEnded") { setPhase("processing"); watchTurn("response", 90_000); }
          if (notice.type === "UserSpeechStarted") { setError(""); setListeningHint(""); setPhase("transcribing"); watchTurn("transcription", 80_000); }
          if (notice.type === "TranscriptFrame" && notice.text) setTranscript(notice.text);
          if (notice.type === "LLMResponse") onConversationChangedRef.current();
          if (notice.type === "TTSChunk") { setPhase("speaking"); watchTurn("playback", 120_000); }
          if (notice.type === "Error") {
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
            setError(runtimeError(notice.code));
            setPhase("listening");
          }
        } catch {
          // Ignore malformed room data; it is never used as application state.
        }
      });
      room.on(RoomEvent.ActiveSpeakersChanged, (speakers) => {
        if (generation.current !== attempt || !microphoneReady || !workerPresent) return;
        if (speakers.some((speaker) => speaker.identity.startsWith("xymphony-worker-"))) {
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

      stage = "connect";
      await room.connect(credentials.url, credentials.token, {
        websocketTimeout: 15_000, peerConnectionTimeout: 20_000,
      });
      if (generation.current !== attempt) { await room.disconnect(); return; }
      room.remoteParticipants.forEach((participant) => handleWorker(participant.identity));
      sessionStatusTimer.current = setInterval(() => {
        if (generation.current !== attempt) return;
        void fetch(`${API_BASE_URL}/v1/projects/${projectId}/sessions/${sessionId}`)
          .then(async (statusResponse) => {
            if (!statusResponse.ok || generation.current !== attempt) return;
            const session: { status?: string; error_code?: string } = await statusResponse.json();
            if (session.status !== "failed" && session.status !== "completed" && session.status !== "terminated" && session.status !== "paused") return;
            clearWorkerTimer();
            await disconnect();
            onSessionChangedRef.current?.();
            if (mounted.current) {
              setError(session.status === "failed"
                ? "The voice worker could not start. Check the published agent's provider credentials and model settings."
                : session.error_code === "voice_worker_failed" ? "The voice worker failed to start. Check the worker logs and provider configuration."
                : session.status === "paused" ? "This session is paused. Start voice again to resume it." : "This session has ended. Create a new session to continue.");
              setPhase("error");
            }
          })
          .catch(() => {
            // Keep the room alive through transient status-check failures.
          });
      }, 2_000);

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
      ready();
    } catch (caught) {
      if (generation.current !== attempt) return;
      const message = stage === "microphone"
        ? microphoneError(caught)
        : caught instanceof Error ? caught.message : "Voice could not connect.";
      await disconnect();
      if (mounted.current) {
        setError(message);
        setPhase("error");
      }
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
          {sessionId ? "Voice uses this session's published agent version and saves the conversation." : "Create or select a session to use voice."}
        </p>
      </div>
      {transcript && <p className="max-w-lg rounded-lg border bg-white px-4 py-3 text-sm text-neutral-700">You said: {transcript}</p>}
      {phase === "listening" && listeningHint && <p role="status" className="max-w-lg text-sm text-neutral-600">{listeningHint}</p>}
      {error && <p role="alert" className="flex max-w-lg items-center gap-2 text-sm text-red-700"><AlertCircle className="h-4 w-4 shrink-0" />{error}</p>}
      {active ? (
        <button type="button" onClick={() => void stop()} disabled={phase === "disconnecting"} className="flex h-11 items-center gap-2 rounded-lg border border-neutral-300 bg-white px-5 text-sm font-medium text-neutral-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 disabled:opacity-50">
          {phase === "disconnecting" ? <Loader2 className="h-4 w-4 animate-spin" /> : <MicOff className="h-4 w-4" />}Stop voice
        </button>
      ) : (
        <button type="button" onClick={() => void start()} disabled={!sessionId} className="flex h-11 items-center gap-2 rounded-lg bg-neutral-950 px-5 text-sm font-medium text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 disabled:opacity-50">
          <Mic className="h-4 w-4" />{phase === "error" ? "Try voice again" : "Start voice"}
        </button>
      )}
    </div>
  );
}
