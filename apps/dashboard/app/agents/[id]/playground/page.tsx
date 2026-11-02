"use client";

import { useParams, useRouter } from "next/navigation";
import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { AlertCircle, Loader2, MessageSquare, Mic, Send, Sparkles } from "lucide-react";
import { API_BASE_URL, getProjectId, pagedItems, responseError } from "../../../lib/api";
import VoiceSession from "../../../components/voice-session";

type AgentVersion = { id: string; version_n: number; status: string };
type SessionInfo = { id: string; agent_id: string; agent_version_id: string; workflow_version_id?: string | null; status: string; error_code?: string | null };
type WorkflowOption = { id: string; label: string };
type StoredMessage = {
  id: string;
  role: "user" | "assistant" | "system";
  parts: { type: string; payload: Record<string, unknown> }[];
  created_at: string;
  status?: string;
};
type ChatMessage = { id: string; role: "user" | "assistant" | "system"; content: string; interrupted?: boolean };

function messageContent(message: StoredMessage): string {
  return message.parts
    .filter((part) => part.type === "text")
    .map((part) => typeof part.payload.text === "string" ? part.payload.text : "")
    .join("");
}

export default function PlaygroundPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const agentId = params?.id ?? "";
  const [versions, setVersions] = useState<AgentVersion[]>([]);
  const [versionId, setVersionId] = useState("");
  const [workflowVersionId, setWorkflowVersionId] = useState("");
  const [workflowOptions, setWorkflowOptions] = useState<WorkflowOption[]>([]);
  const [workflowError, setWorkflowError] = useState("");
  const [sessions, setSessions] = useState<SessionInfo[]>([]);
  const [sessionId, setSessionId] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [sessionAction, setSessionAction] = useState<"stop" | "resume" | "complete" | null>(null);
  const [error, setError] = useState("");
  const [mode, setMode] = useState<"text" | "voice">("text");
  const [voiceActive, setVoiceActive] = useState(false);
  const historyRequest = useRef(0);
  const pendingCreate = useRef<{ signature: string; key: string } | null>(null);
  const pendingText = useRef<{ session: string; content: string; key: string } | null>(null);

  const projectPath = `/v1/projects/${getProjectId()}`;
  const selectedSession = sessions.find((session) => session.id === sessionId);
  const sessionEnded = selectedSession?.status === "completed" || selectedSession?.status === "failed" || selectedSession?.status === "terminated";
  const sessionPaused = selectedSession?.status === "paused";

  const syncSessionUrl = useCallback((id?: string) => {
    const url = new URL(window.location.href);
    if (id) url.searchParams.set("session", id);
    else url.searchParams.delete("session");
    router.replace(`${url.pathname}${url.search}${url.hash}`, { scroll: false });
  }, [router]);

  const loadHistory = useCallback(async (id: string) => {
    const request = ++historyRequest.current;
    const data = { items: await pagedItems<StoredMessage>(`${API_BASE_URL}${projectPath}/sessions/${id}/messages`) };
    if (request !== historyRequest.current) return;
    setMessages(data.items.map((message) => ({
      id: message.id,
      role: message.role,
      content: messageContent(message),
      interrupted: message.status === "interrupted",
    })).filter((message) => message.role === "user" || message.role === "assistant"));
  }, [projectPath]);

  const load = useCallback(async () => {
    if (!agentId || !getProjectId()) {
      setError("Select a project and agent before opening the Playground.");
      setLoading(false);
      return;
    }
    setLoading(true);
    setError("");
    try {
      const [versionData, sessionData] = await Promise.all([
        pagedItems<AgentVersion>(`${API_BASE_URL}${projectPath}/agents/${agentId}/versions`).then((items) => ({ items })),
        pagedItems<SessionInfo>(`${API_BASE_URL}${projectPath}/sessions`).then((items) => ({ items })),
      ]);
      const published = versionData.items.filter((version) => version.status === "published");
      const agentSessions = sessionData.items.filter((item) => item.agent_id === agentId);
      setVersions(published);
      try {
        const workflows = { items: await pagedItems<{ id: string; name: string }>(`${API_BASE_URL}${projectPath}/workflows`) };
        const options: WorkflowOption[][] = [];
        for (const workflow of workflows.items) {
          const versions = { items: await pagedItems<{ id: string; version_n: number; status: string }>(`${API_BASE_URL}${projectPath}/workflows/${workflow.id}/versions`) };
          options.push(versions.items.filter((version) => version.status === "published").map((version) => ({ id: version.id, label: `${workflow.name} · version ${version.version_n}` })));
        }
        setWorkflowOptions(options.flat());
        setWorkflowError("");
      } catch (caught) {
        setWorkflowOptions([]);
        setWorkflowError(caught instanceof Error ? caught.message : "Workflows are unavailable.");
      }

      const url = new URL(window.location.href);
      const requestedId = url.searchParams.get("session")?.trim() ?? "";
      let requestedSession = requestedId
        ? agentSessions.find((item) => item.id === requestedId)
        : undefined;
      if (requestedId && !requestedSession) {
        const requestedResponse = await fetch(
          `${API_BASE_URL}${projectPath}/sessions/${encodeURIComponent(requestedId)}`,
          { signal: AbortSignal.timeout(10_000) },
        );
        if (requestedResponse.ok) {
          const candidate: SessionInfo = await requestedResponse.json();
          if (candidate.agent_id === agentId) requestedSession = candidate;
        } else if (requestedResponse.status !== 404 && requestedResponse.status !== 422) {
          throw await responseError(requestedResponse);
        }
      }
      setSessions(
        requestedSession && !agentSessions.some((item) => item.id === requestedSession?.id)
          ? [requestedSession, ...agentSessions]
          : agentSessions,
      );

      if (requestedSession) {
        setSessionId(requestedSession.id);
        setVersionId(requestedSession.agent_version_id);
        setWorkflowVersionId(requestedSession.workflow_version_id ?? "");
        localStorage.setItem(`xymphony_session_${agentId}`, requestedSession.id);
        await loadHistory(requestedSession.id);
      } else {
        if (url.searchParams.has("session")) syncSessionUrl();
        const remembered = localStorage.getItem(`xymphony_session_${agentId}`);
        const resume = agentSessions.find((item) => item.id === remembered);
        if (resume) {
          setSessionId(resume.id);
          setVersionId(resume.agent_version_id);
          setWorkflowVersionId(resume.workflow_version_id ?? "");
          await loadHistory(resume.id);
        } else {
          if (remembered) localStorage.removeItem(`xymphony_session_${agentId}`);
          setSessionId("");
          setVersionId(published[0]?.id ?? "");
          setWorkflowVersionId("");
          setMessages([]);
        }
      }
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Unable to load playground data.");
    } finally {
      setLoading(false);
    }
  }, [agentId, loadHistory, projectPath, syncSessionUrl]);

  // eslint-disable-next-line react-hooks/set-state-in-effect -- Restore the session and messages when the Playground opens.
  useEffect(() => { void load(); }, [load]);

  useEffect(() => {
    if (mode !== "voice" || !sessionId) return;
    let polling = false;
    let obsolete = false;
    const timer = window.setInterval(() => {
      if (polling) return;
      polling = true;
      void loadHistory(sessionId).catch((caught) => {
        if (obsolete) return;
        setError(caught instanceof Error ? caught.message : "Unable to load voice conversation.");
      }).finally(() => { polling = false; });
    }, 3000);
    return () => { obsolete = true; historyRequest.current += 1; window.clearInterval(timer); };
  }, [mode, sessionId, loadHistory]);

  async function openSession(id: string) {
    setError("");
    if (!id) {
      historyRequest.current += 1;
      setSessionId("");
      setVersionId(versions[0]?.id ?? "");
      setWorkflowVersionId("");
      setMessages([]);
      localStorage.removeItem(`xymphony_session_${agentId}`);
      syncSessionUrl();
      return;
    }
    const session = sessions.find((item) => item.id === id && item.agent_id === agentId);
    if (!session) {
      setError("That session is not available for this agent.");
      return;
    }
    setSessionId(id);
    setMessages([]);
    localStorage.setItem(`xymphony_session_${agentId}`, id);
    setVersionId(session.agent_version_id);
    setWorkflowVersionId(session.workflow_version_id ?? "");
    syncSessionUrl(id);
    try {
      await loadHistory(id);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Unable to load session history.");
    }
  }

  async function createSession() {
    if (!versionId) return;
    setError("");
    setLoading(true);
    const signature = JSON.stringify([projectPath, agentId, versionId, workflowVersionId]);
    if (pendingCreate.current?.signature !== signature) pendingCreate.current = { signature, key: crypto.randomUUID() };
    try {
      const response = await fetch(`${API_BASE_URL}${projectPath}/sessions`, {
        method: "POST",
        signal: AbortSignal.timeout(15_000),
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ agent_id: agentId, agent_version_id: versionId, workflow_version_id: workflowVersionId || null, channel: "playground", client_request_id: pendingCreate.current.key }),
      });
      if (!response.ok) throw await responseError(response);
      const session: SessionInfo = await response.json();
      pendingCreate.current = null;
      const next = [session, ...sessions];
      setSessions(next);
      historyRequest.current += 1;
      setSessionId(session.id);
      localStorage.setItem(`xymphony_session_${agentId}`, session.id);
      syncSessionUrl(session.id);
      setMessages([]);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Unable to create a session.");
    } finally {
      setLoading(false);
    }
  }

  async function changeSession(action: "stop" | "resume" | "complete") {
    if (!sessionId || sessionAction) return;
    if (action === "complete" && !window.confirm("End this session permanently? You can still inspect its history.")) return;
    setSessionAction(action);
    setError("");
    try {
      const response = await fetch(`${API_BASE_URL}${projectPath}/sessions/${sessionId}/${action}`, { method: "POST", signal: AbortSignal.timeout(15_000) });
      if (!response.ok) throw await responseError(response);
      const updated: SessionInfo = await response.json();
      setSessions((current) => current.map((session) => session.id === updated.id ? updated : session));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : `Unable to ${action} this session.`);
    } finally {
      setSessionAction(null);
    }
  }

  const refreshSession = useCallback(async () => {
    if (!sessionId) return;
    const response = await fetch(`${API_BASE_URL}${projectPath}/sessions/${sessionId}`, { signal: AbortSignal.timeout(10_000) });
    if (!response.ok) return;
    const updated: SessionInfo = await response.json();
    setSessions((current) => current.map((session) => session.id === updated.id ? updated : session));
  }, [projectPath, sessionId]);

  async function sendMessage(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const content = input.trim();
    if (!content || !sessionId || sending || sessionPaused || sessionEnded) return;
    setSending(true);
    setError("");
    const localId = crypto.randomUUID();
    if (pendingText.current?.session !== sessionId || pendingText.current.content !== content) {
      pendingText.current = { session: sessionId, content, key: localId };
    }
    setMessages((previous) => [...previous, { id: localId, role: "user", content }]);
    setInput("");
    try {
      const response = await fetch(`${API_BASE_URL}${projectPath}/sessions/${sessionId}/messages`, {
        method: "POST",
        signal: AbortSignal.timeout(125_000),
        headers: { "Content-Type": "application/json", "Idempotency-Key": pendingText.current.key },
        body: JSON.stringify({ content }),
      });
      if (!response.ok) throw await responseError(response);
      const result: { role: "assistant"; content: string } = await response.json();
      if (!result.content.trim()) throw new Error("The agent returned an empty response.");
      pendingText.current = null;
      setMessages((previous) => [...previous, { id: crypto.randomUUID(), role: "assistant", content: result.content }]);
      try {
        await refreshSession();
      } catch {
        setError("The answer was saved, but session status could not be refreshed. Reload to update it.");
      }
    } catch (caught) {
      setMessages((previous) => previous.filter((message) => message.id !== localId));
      setInput(content);
      setError(caught instanceof Error ? caught.message : "Message could not be sent.");
    } finally {
      setSending(false);
    }
  }

  return (
    <section className="mx-auto flex h-[calc(100vh-120px)] max-w-[1100px] flex-col px-8 py-6">
      <header className="mb-4 flex flex-wrap items-center justify-between gap-3 border-b pb-4">
        <div>
          <h2 className="text-xl font-semibold">Playground</h2>
          <p className="text-sm text-neutral-500">Text and voice use the published agent runtime and save conversation in this session.</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <label className="sr-only" htmlFor="published-version">Published version</label>
          <select id="published-version" value={versionId} onChange={(event) => setVersionId(event.target.value)} disabled={Boolean(sessionId) || versions.length === 0} className="h-9 rounded border px-2 text-sm">
            {versions.length === 0 && <option value="">No published version</option>}
            {versions.map((version) => <option key={version.id} value={version.id}>Version {version.version_n}</option>)}
          </select>
          <label className="sr-only" htmlFor="published-workflow">Published workflow</label>
          <select id="published-workflow" value={workflowVersionId} onChange={(event) => setWorkflowVersionId(event.target.value)} disabled={Boolean(sessionId) || loading} title={workflowError || "Optional published workflow for the next session"} className="h-9 max-w-52 rounded border px-2 text-sm disabled:opacity-50">
            <option value="">No workflow</option>
            {workflowOptions.map((workflow) => <option key={workflow.id} value={workflow.id}>{workflow.label}</option>)}
          </select>
          {sessions.length > 0 && <select aria-label="Resume session" value={sessionId} onChange={(event) => void openSession(event.target.value)} disabled={loading} className="h-9 max-w-48 rounded border px-2 text-sm disabled:opacity-50">
            <option value="">Choose a session</option>
            {sessions.map((session) => <option key={session.id} value={session.id}>{session.id.slice(0, 8)} · {session.status}</option>)}
          </select>}
          <button type="button" onClick={() => void createSession()} disabled={loading || !versionId} className="h-9 rounded bg-neutral-950 px-3 text-sm text-white disabled:opacity-50">New session</button>
        </div>
      </header>
      {workflowError && <p role="status" className="mb-3 text-xs text-neutral-600">Workflow selection unavailable: {workflowError}</p>}
      {sessionId && <div className="mb-3 flex flex-wrap items-center gap-2 text-sm">
        <span className="rounded border bg-neutral-50 px-2 py-1 capitalize">{selectedSession?.status ?? "Loading"}</span>
        {selectedSession?.workflow_version_id && <span className="text-neutral-500">Workflow pinned</span>}
        {selectedSession?.error_code && <span role="alert" className="text-red-700">{selectedSession.error_code.replaceAll("_", " ")}</span>}
        {!sessionPaused && !sessionEnded && <button type="button" onClick={() => void changeSession("stop")} disabled={sessionAction !== null} className="rounded border px-2 py-1 disabled:opacity-50">{sessionAction === "stop" ? "Stopping…" : "Pause session"}</button>}
        {sessionPaused && <button type="button" onClick={() => void changeSession("resume")} disabled={sessionAction !== null} className="rounded border px-2 py-1 disabled:opacity-50">{sessionAction === "resume" ? "Resuming…" : "Resume session"}</button>}
        {!sessionEnded && <button type="button" onClick={() => void changeSession("complete")} disabled={sessionAction !== null} className="rounded border px-2 py-1 text-red-700 disabled:opacity-50">{sessionAction === "complete" ? "Ending…" : "End session"}</button>}
      </div>}
      {error && <div role="alert" className="mb-3 flex items-center gap-2 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-700"><AlertCircle className="h-4 w-4 shrink-0" />{error}</div>}
      <div className="mb-3 flex w-fit gap-1 rounded-lg border bg-neutral-50 p-1" role="group" aria-label="Playground mode">
        <button type="button" aria-pressed={mode === "text"} onClick={() => setMode("text")} className={`flex items-center gap-2 rounded-md px-4 py-2 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 ${mode === "text" ? "bg-white text-neutral-950 shadow-sm" : "text-neutral-500 hover:text-neutral-900"}`}><MessageSquare className="h-4 w-4" />Text</button>
        <button type="button" aria-pressed={mode === "voice"} onClick={() => setMode("voice")} className={`flex items-center gap-2 rounded-md px-4 py-2 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 ${mode === "voice" ? "bg-white text-neutral-950 shadow-sm" : "text-neutral-500 hover:text-neutral-900"}`}><Mic className="h-4 w-4" />Voice</button>
      </div>
      {mode === "voice" && (sessionEnded ? <p className="rounded border bg-neutral-50 p-4 text-sm">This session has ended. Its conversation remains available below.</p> : <VoiceSession key={sessionId} sessionId={sessionId} onActiveChanged={setVoiceActive} onConversationChanged={() => { if (sessionId) void loadHistory(sessionId); }} onSessionChanged={() => { void refreshSession(); }} />)}
      <div className={`${mode === "voice" ? "mt-3 h-64 min-h-40 max-h-[60vh] resize-y shrink-0" : "flex-1"} space-y-4 overflow-y-auto rounded-xl border bg-neutral-50 p-5`} aria-label="Conversation history">
        {loading ? <p className="text-sm text-neutral-500">Loading sessions and published versions…</p> : messages.length === 0 ? <div className="flex h-full flex-col items-center justify-center text-center text-neutral-500"><Sparkles className="mb-3 h-7 w-7" /><p className="font-medium">{sessionId ? "This session has no messages yet." : "Create or choose a session to start."}</p></div> : messages.map((message) => <article key={message.id} className={`flex ${message.role === "user" ? "justify-end" : "justify-start"}`}><div className={`max-w-[80%] whitespace-pre-wrap rounded-2xl px-4 py-3 text-sm ${message.role === "user" ? "bg-neutral-950 text-white" : "border bg-white text-neutral-900"}`}><p className="mb-1 text-[10px] font-semibold uppercase opacity-60">{message.role}</p>{message.interrupted && <p className="mb-2 text-xs font-medium">Interrupted delivery — generated text below may not have been heard.</p>}{message.content}</div></article>)}
        {sending && <div className="flex items-center gap-2 text-sm text-neutral-500"><Loader2 className="h-4 w-4 animate-spin" />Waiting for the agent response…</div>}
      </div>
      <form onSubmit={sendMessage} className="mt-3 flex items-end gap-2">
        <textarea aria-label="Message" rows={2} value={input} onChange={(event) => setInput(event.target.value)}
          onKeyDown={(event) => { if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); } }}
          disabled={!sessionId || sending || sessionPaused || sessionEnded || (mode === "voice" && voiceActive)} maxLength={16_000}
          placeholder={mode === "voice" && voiceActive ? "Stop voice to send a typed message" : sessionPaused ? "Resume this session to continue" : sessionEnded ? "This session has ended" : sessionId ? "Write a message… (Shift+Enter for a new line)" : "Create or select a session first"}
          className="min-h-11 max-h-64 min-w-0 flex-1 resize-y rounded-lg border px-3 py-2 text-sm disabled:bg-neutral-100" />
        <button type="submit" disabled={!sessionId || !input.trim() || sending || sessionPaused || sessionEnded || (mode === "voice" && voiceActive)} className="flex h-11 shrink-0 items-center gap-2 rounded-lg bg-neutral-950 px-4 text-sm text-white disabled:opacity-40"><Send className="h-4 w-4" />Send</button>
      </form>
    </section>
  );
}
