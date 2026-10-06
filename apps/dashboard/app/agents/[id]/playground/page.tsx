"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { FormEvent, KeyboardEvent, useCallback, useEffect, useRef, useState } from "react";
import { AlertCircle, Loader2, MessageSquare, Mic, RefreshCw, Send, Sparkles } from "lucide-react";
import { API_BASE_URL, getProjectId, responseError } from "../../../lib/api";
import VoiceSession from "../../../components/voice-session";

type AgentVersion = { id: string; version_n: number; status: string };
type SessionInfo = { id: string; agent_id: string; agent_version_id: string; status: string };
type StoredMessage = {
  id: string;
  role: "user" | "assistant" | "system";
  parts: { type: string; payload: Record<string, unknown> }[];
  created_at: string;
};
type ChatMessage = { id: string; role: "user" | "assistant"; content: string };

function messageContent(message: StoredMessage): string {
  return message.parts
    .filter((part) => part.type === "text")
    .map((part) => typeof part.payload.text === "string" ? part.payload.text : "")
    .join("");
}

function sessionLabel(session: SessionInfo): string {
  return `${session.id.slice(0, 8)} · ${session.status.replaceAll("_", " ")}`;
}

export default function PlaygroundPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const agentId = params?.id ?? "";
  const projectId = getProjectId();
  const projectPath = `/v1/projects/${projectId}`;
  const [versions, setVersions] = useState<AgentVersion[]>([]);
  const [versionId, setVersionId] = useState("");
  const [sessions, setSessions] = useState<SessionInfo[]>([]);
  const [sessionId, setSessionId] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [creatingSession, setCreatingSession] = useState(false);
  const [switchingSessionId, setSwitchingSessionId] = useState("");
  const [sending, setSending] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [actionError, setActionError] = useState("");
  const [mode, setMode] = useState<"text" | "voice">("text");
  const loadRequest = useRef(0);
  const historyRequest = useRef(0);
  const sessionSwitchRequest = useRef(0);
  const activeSession = useRef("");
  const hasLoaded = useRef(false);
  const sendingRef = useRef(false);
  const conversationPane = useRef<HTMLDivElement>(null);
  const composerForm = useRef<HTMLFormElement>(null);

  const syncSessionUrl = useCallback((id?: string) => {
    const url = new URL(window.location.href);
    if (id) url.searchParams.set("session", id);
    else url.searchParams.delete("session");
    router.replace(`${url.pathname}${url.search}${url.hash}`, { scroll: false });
  }, [router]);

  const fetchHistory = useCallback(async (id: string): Promise<ChatMessage[]> => {
    const response = await fetch(`${API_BASE_URL}${projectPath}/sessions/${encodeURIComponent(id)}/messages`);
    if (!response.ok) throw await responseError(response);
    const data: { items: StoredMessage[] } = await response.json();
    if (!Array.isArray(data.items)) throw new Error("The conversation response was invalid. Retry loading it.");
    return data.items
      .map((message) => ({ id: message.id, role: message.role, content: messageContent(message) }))
      .filter((message): message is ChatMessage =>
        (message.role === "user" || message.role === "assistant") && Boolean(message.content),
      );
  }, [projectPath]);

  const loadHistory = useCallback(async (id: string) => {
    const request = ++historyRequest.current;
    const result = await fetchHistory(id);
    if (request === historyRequest.current && activeSession.current === id) setMessages(result);
  }, [fetchHistory]);

  const load = useCallback(async () => {
    if (!agentId || !projectId) {
      setLoadError("Select a project and agent before opening the Playground.");
      setLoading(false);
      return;
    }
    const request = ++loadRequest.current;
    const isInitialLoad = !hasLoaded.current;
    if (isInitialLoad) setLoading(true);
    else setRefreshing(true);
    setLoadError("");
    setActionError("");
    try {
      const [versionResponse, sessionResponse] = await Promise.all([
        fetch(`${API_BASE_URL}${projectPath}/agents/${agentId}/versions`),
        fetch(`${API_BASE_URL}${projectPath}/sessions`),
      ]);
      if (!versionResponse.ok) throw await responseError(versionResponse);
      if (!sessionResponse.ok) throw await responseError(sessionResponse);
      const versionData: { items: AgentVersion[] } = await versionResponse.json();
      const sessionData: { items: SessionInfo[] } = await sessionResponse.json();
      if (!Array.isArray(versionData.items) || !Array.isArray(sessionData.items)) {
        throw new Error("The Playground data response was invalid. Please retry.");
      }
      const published = versionData.items.filter((version) => version.status === "published");
      const agentSessions = sessionData.items.filter((item) => item.agent_id === agentId);

      const url = new URL(window.location.href);
      const requestedId = url.searchParams.get("session")?.trim() ?? "";
      let requestedSession = requestedId
        ? agentSessions.find((item) => item.id === requestedId)
        : undefined;
      if (requestedId && !requestedSession) {
        const requestedResponse = await fetch(
          `${API_BASE_URL}${projectPath}/sessions/${encodeURIComponent(requestedId)}`,
        );
        if (requestedResponse.ok) {
          const candidate: SessionInfo = await requestedResponse.json();
          if (candidate.agent_id === agentId) requestedSession = candidate;
        } else if (requestedResponse.status !== 404 && requestedResponse.status !== 422) {
          throw await responseError(requestedResponse);
        }
      }
      if (loadRequest.current !== request) return;

      const remembered = localStorage.getItem(`xymphony_session_${agentId}`);
      const resume = requestedSession ?? agentSessions.find((item) => item.id === remembered);
      const nextSessions = resume && !agentSessions.some((item) => item.id === resume.id)
        ? [resume, ...agentSessions]
        : agentSessions;
      const restoredMessages = resume ? await fetchHistory(resume.id) : [];
      if (loadRequest.current !== request) return;

      setVersions(published);
      setSessions(nextSessions);
      setVersionId(resume?.agent_version_id ?? published[0]?.id ?? "");
      activeSession.current = resume?.id ?? "";
      historyRequest.current += 1;
      setSessionId(resume?.id ?? "");
      setMessages(restoredMessages);
      hasLoaded.current = true;
      if (resume) {
        localStorage.setItem(`xymphony_session_${agentId}`, resume.id);
        if (url.searchParams.get("session") !== resume.id) syncSessionUrl(resume.id);
      } else {
        if (requestedId) syncSessionUrl();
        if (remembered) localStorage.removeItem(`xymphony_session_${agentId}`);
      }
    } catch (caught) {
      if (loadRequest.current === request) {
        setLoadError(caught instanceof Error ? caught.message : "Unable to load Playground data.");
      }
    } finally {
      if (loadRequest.current === request) {
        setLoading(false);
        setRefreshing(false);
      }
    }
  }, [agentId, fetchHistory, projectId, projectPath, syncSessionUrl]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- Restore the session and messages when the Playground opens.
    void load();
    return () => {
      loadRequest.current += 1;
      historyRequest.current += 1;
      sessionSwitchRequest.current += 1;
    };
  }, [load]);

  useEffect(() => {
    if (mode !== "voice" || !sessionId) return;
    const timer = window.setInterval(() => {
      void loadHistory(sessionId).catch((caught) => {
        if (activeSession.current === sessionId) {
          setActionError(caught instanceof Error ? caught.message : "Unable to refresh this conversation.");
        }
      });
    }, 3000);
    return () => window.clearInterval(timer);
  }, [mode, sessionId, loadHistory]);

  useEffect(() => {
    const pane = conversationPane.current;
    if (pane) pane.scrollTo({ top: pane.scrollHeight, behavior: "smooth" });
  }, [messages, sending]);

  async function openSession(id: string) {
    if (!id || id === activeSession.current || sendingRef.current) return;
    const session = sessions.find((item) => item.id === id && item.agent_id === agentId);
    if (!session) {
      setActionError("That session is not available for this agent. Refresh the session list and try again.");
      return;
    }
    const request = ++sessionSwitchRequest.current;
    setSwitchingSessionId(id);
    setActionError("");
    try {
      const nextMessages = await fetchHistory(id);
      if (request !== sessionSwitchRequest.current) return;
      activeSession.current = id;
      setSessionId(id);
      setVersionId(session.agent_version_id);
      setMessages(nextMessages);
      localStorage.setItem(`xymphony_session_${agentId}`, id);
      syncSessionUrl(id);
    } catch (caught) {
      if (request === sessionSwitchRequest.current) {
        setActionError(caught instanceof Error ? caught.message : "Unable to load this conversation. Your current session is unchanged.");
      }
    } finally {
      if (request === sessionSwitchRequest.current) setSwitchingSessionId("");
    }
  }

  async function createSession() {
    if (!versionId || creatingSession || sendingRef.current) return;
    setActionError("");
    setCreatingSession(true);
    try {
      const response = await fetch(`${API_BASE_URL}${projectPath}/sessions`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ agent_id: agentId, agent_version_id: versionId, channel: "playground" }),
      });
      if (!response.ok) throw await responseError(response);
      const session: SessionInfo = await response.json();
      if (!session.id || session.agent_id !== agentId) throw new Error("The API returned an invalid session. Refresh and try again.");
      historyRequest.current += 1;
      sessionSwitchRequest.current += 1;
      activeSession.current = session.id;
      setSessions((current) => [session, ...current.filter((item) => item.id !== session.id)]);
      setSessionId(session.id);
      setMessages([]);
      localStorage.setItem(`xymphony_session_${agentId}`, session.id);
      syncSessionUrl(session.id);
    } catch (caught) {
      setActionError(caught instanceof Error ? caught.message : "Unable to create a session. Your current conversation is unchanged.");
    } finally {
      setCreatingSession(false);
    }
  }

  async function sendMessage(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const content = input.trim();
    const targetSession = activeSession.current;
    if (!content || !targetSession || sendingRef.current) return;
    sendingRef.current = true;
    setSending(true);
    setActionError("");
    const localId = crypto.randomUUID();
    setMessages((previous) => [...previous, { id: localId, role: "user", content }]);
    setInput("");
    try {
      const response = await fetch(`${API_BASE_URL}${projectPath}/sessions/${targetSession}/messages`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content }),
      });
      if (!response.ok) throw await responseError(response);
      const result: { role: "assistant"; content: string } = await response.json();
      if (!result.content.trim()) throw new Error("The agent returned an empty response.");
      if (activeSession.current === targetSession) {
        setMessages((previous) => [...previous, { id: crypto.randomUUID(), role: "assistant", content: result.content }]);
      }
    } catch (caught) {
      if (activeSession.current === targetSession) {
        setMessages((previous) => previous.filter((message) => message.id !== localId));
        setInput(content);
        setActionError(caught instanceof Error ? caught.message : "Message could not be sent. Your text has been restored so you can retry.");
      }
    } finally {
      sendingRef.current = false;
      setSending(false);
    }
  }

  function handleComposerKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      composerForm.current?.requestSubmit();
    }
  }

  const currentSession = sessions.find((session) => session.id === sessionId);
  const sendDisabled = !sessionId || !input.trim() || sending || loading || Boolean(switchingSessionId);

  return (
    <section className="mx-auto flex min-h-[calc(100dvh-13rem)] max-w-[1100px] min-w-0 flex-col gap-3 px-4 py-5 sm:px-6 sm:py-6 lg:px-8">
      <header className="flex min-w-0 flex-col gap-3 border-b border-neutral-200 pb-4 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0">
          <p className="text-[10px] font-medium uppercase tracking-[0.12em] text-neutral-400">Agent testing</p>
          <h2 className="mt-1 text-xl font-semibold">Playground</h2>
          <p className="mt-1 max-w-2xl text-sm leading-5 text-neutral-500">Test the published agent. Conversations are saved to their session.</p>
        </div>
        <div className="flex min-w-0 flex-col gap-2 sm:items-end">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <label className="sr-only" htmlFor="published-version">Published version</label>
            <select id="published-version" value={versionId} onChange={(event) => setVersionId(event.target.value)} disabled={Boolean(sessionId) || versions.length === 0 || loading || creatingSession} className="h-9 min-w-0 max-w-full rounded-lg border border-neutral-200 bg-white px-2.5 text-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 disabled:bg-neutral-100 disabled:text-neutral-500">
              {versions.length === 0 && <option value="">No published version</option>}
              {versions.map((version) => <option key={version.id} value={version.id}>Version {version.version_n}</option>)}
            </select>
            <button type="button" onClick={() => void createSession()} disabled={loading || refreshing || creatingSession || sending || !versionId} className="inline-flex h-9 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-neutral-950 px-3 text-sm font-medium text-white transition-colors hover:bg-neutral-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 disabled:cursor-not-allowed disabled:bg-neutral-300" aria-label="Create a new session">
              {creatingSession ? <Loader2 className="h-4 w-4 animate-spin" /> : null}{creatingSession ? "Creating…" : "New session"}
            </button>
            <button type="button" onClick={() => void load()} disabled={loading || refreshing || creatingSession} className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-neutral-200 bg-white text-neutral-700 hover:bg-neutral-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 disabled:cursor-not-allowed disabled:opacity-50" aria-label="Refresh sessions and versions" title="Refresh sessions and versions">
              <RefreshCw className={`h-4 w-4 ${refreshing ? "animate-spin" : ""}`} />
            </button>
          </div>
          {sessions.length > 0 && <div className="flex min-w-0 items-center gap-2">
            <label className="shrink-0 text-xs text-neutral-500" htmlFor="playground-session">Session</label>
            <select id="playground-session" value={sessionId} onChange={(event) => void openSession(event.target.value)} disabled={loading || creatingSession || sending || Boolean(switchingSessionId)} className="h-9 min-w-0 max-w-full rounded-lg border border-neutral-200 bg-white px-2.5 text-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 disabled:bg-neutral-100 disabled:text-neutral-500 sm:max-w-56" aria-label="Select a saved session">
              {!sessionId && <option value="" disabled>Select a saved session</option>}
              {sessions.map((session) => <option key={session.id} value={session.id}>{sessionLabel(session)}</option>)}
            </select>
            {switchingSessionId && <span role="status" className="inline-flex items-center gap-1 text-xs text-neutral-500"><Loader2 className="h-3.5 w-3.5 animate-spin" />Loading</span>}
          </div>}
        </div>
      </header>

      {(loadError || actionError) && <div role="alert" className="flex min-w-0 flex-col gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800 sm:flex-row sm:items-center sm:justify-between">
        <span className="flex min-w-0 items-start gap-2 break-words"><AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />{loadError || actionError}</span>
        {loadError && <button type="button" onClick={() => void load()} disabled={loading || refreshing} className="inline-flex shrink-0 items-center gap-1.5 self-start rounded px-2 py-1 text-xs font-medium text-red-900 underline underline-offset-2 hover:bg-red-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-red-900 disabled:opacity-50 sm:self-auto">{refreshing ? "Retrying…" : "Retry loading"}</button>}
      </div>}

      <div className="flex w-fit gap-1 rounded-lg border border-neutral-200 bg-neutral-50 p-1" role="group" aria-label="Playground mode">
        <button type="button" aria-pressed={mode === "text"} onClick={() => setMode("text")} disabled={sending} title={sending ? "Wait for the current message to finish before switching modes." : undefined} className={`inline-flex items-center gap-2 rounded-md px-3 py-2 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 disabled:cursor-not-allowed disabled:opacity-50 ${mode === "text" ? "bg-white text-neutral-950 shadow-sm" : "text-neutral-500 hover:text-neutral-900"}`}><MessageSquare className="h-4 w-4" />Text</button>
        <button type="button" aria-pressed={mode === "voice"} onClick={() => setMode("voice")} disabled={sending} title={sending ? "Wait for the current message to finish before switching modes." : undefined} className={`inline-flex items-center gap-2 rounded-md px-3 py-2 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 disabled:cursor-not-allowed disabled:opacity-50 ${mode === "voice" ? "bg-white text-neutral-950 shadow-sm" : "text-neutral-500 hover:text-neutral-900"}`}><Mic className="h-4 w-4" />Voice</button>
      </div>

      {mode === "voice" && <div className="min-h-[15rem] shrink-0 overflow-hidden rounded-xl"><VoiceSession key={sessionId || "no-session"} sessionId={sessionId} onConversationChanged={() => { if (sessionId) void loadHistory(sessionId).catch((caught) => setActionError(caught instanceof Error ? caught.message : "Unable to refresh this conversation.")); }} /></div>}

      <div ref={conversationPane} className={`${mode === "voice" ? "max-h-[35dvh] min-h-[9rem]" : "min-h-[16rem] flex-1"} min-w-0 space-y-4 overflow-y-auto overscroll-contain rounded-xl border border-neutral-200 bg-neutral-50 p-3 sm:p-5`} aria-label="Conversation history" aria-live="polite" aria-busy={loading || Boolean(switchingSessionId)}>
        {loading ? <div role="status" className="flex h-full min-h-32 items-center justify-center gap-2 text-sm text-neutral-500"><Loader2 className="h-4 w-4 animate-spin" />Loading sessions and published versions…</div>
          : messages.length === 0 ? <div className="flex min-h-48 flex-col items-center justify-center px-3 text-center text-neutral-500">
            <Sparkles className="mb-3 h-7 w-7 text-neutral-400" />
            <p className="font-medium text-neutral-700">{sessionId ? "This session is ready for a conversation." : "Start a test session"}</p>
            <p className="mt-1 max-w-sm text-sm leading-5">{sessionId ? "Send a message or start voice to test the published agent." : versions.length ? "Choose a published version and create a session. Your conversation will be saved so you can return to it later." : "Publish an agent version before you can start a Playground session."}</p>
            {!sessionId && !versions.length && <Link href={`/agents/${agentId}/versions`} className="mt-3 rounded text-sm font-medium text-neutral-800 underline underline-offset-2 hover:text-neutral-950 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900">View agent versions</Link>}
          </div>
          : messages.map((message) => <article key={message.id} className={`flex min-w-0 ${message.role === "user" ? "justify-end" : "justify-start"}`}>
            <div className={`min-w-0 max-w-[92%] overflow-hidden rounded-2xl px-3 py-2.5 text-sm sm:max-w-[82%] sm:px-4 sm:py-3 ${message.role === "user" ? "bg-neutral-950 text-white" : "border border-neutral-200 bg-white text-neutral-900"}`}>
              <p className="mb-1 text-[10px] font-semibold uppercase tracking-wide opacity-60">{message.role === "user" ? "You" : "Assistant"}</p>
              <p className="break-words [overflow-wrap:anywhere] whitespace-pre-wrap leading-relaxed">{message.content}</p>
            </div>
          </article>)}
        {sending && <div role="status" className="flex items-center gap-2 text-sm text-neutral-500"><Loader2 className="h-4 w-4 animate-spin" />Waiting for the agent response…</div>}
      </div>

      {mode === "text" && <form ref={composerForm} onSubmit={sendMessage} className="flex min-w-0 items-end gap-2">
        <label className="sr-only" htmlFor="playground-message">Message</label>
        <div className="min-w-0 flex-1">
          <textarea id="playground-message" value={input} onChange={(event) => setInput(event.target.value)} onKeyDown={handleComposerKeyDown} disabled={!sessionId || sending || loading || Boolean(switchingSessionId)} maxLength={16_000} rows={2} placeholder={sessionId ? "Write a message… (Enter to send, Shift+Enter for a new line)" : "Create or select a session first"} className="block min-h-11 w-full resize-y rounded-lg border border-neutral-200 bg-white px-3 py-2.5 text-sm leading-5 outline-none placeholder:text-neutral-400 focus-visible:border-neutral-400 focus-visible:ring-2 focus-visible:ring-neutral-200 disabled:cursor-not-allowed disabled:bg-neutral-100 disabled:text-neutral-500" />
          <p className="mt-1 text-right text-[10px] text-neutral-400">{input.length.toLocaleString()} / 16,000</p>
        </div>
        <button type="submit" disabled={sendDisabled} className="inline-flex h-11 shrink-0 items-center justify-center gap-2 rounded-lg bg-neutral-950 px-3 text-sm font-medium text-white transition-colors hover:bg-neutral-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 disabled:cursor-not-allowed disabled:bg-neutral-300 sm:px-4" aria-label={sending ? "Sending message" : "Send message"}>
          {sending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}<span className="hidden sm:inline">{sending ? "Sending" : "Send"}</span>
        </button>
      </form>}
      {mode === "text" && sessionId && currentSession && <p className="-mt-2 text-right text-[10px] text-neutral-400">Session {sessionLabel(currentSession)} · pinned to version {versions.find((version) => version.id === currentSession.agent_version_id)?.version_n ?? "saved"}</p>}
    </section>
  );
}
