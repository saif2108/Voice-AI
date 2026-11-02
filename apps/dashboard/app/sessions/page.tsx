"use client";

import { getProjectId, pagedItems } from "../lib/api";

import { useEffect, useState } from "react";
import Link from "next/link";
import { MessageSquare, Search, ArrowUpRight } from "lucide-react";
import DashboardShell from "../components/dashboard-shell";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

interface SessionInfo {
  id: string;
  agent_id: string;
  agent_version_id?: string;
  workflow_version_id?: string | null;
  created_by?: string | null;
  updated_at?: string;
  error_code?: string | null;
  channel: string;
  status: string;
  started_at: string;
}

interface PersistedMessage {
  id: string;
  role: string;
  status?: string;
  parts: { type: string; payload: Record<string, unknown>; metadata?: Record<string, unknown> }[];
}

type WorkflowRun = {
  id: string;
  status: string;
  current_node_id: string | null;
  completed_node_ids: string[];
  error_code: string | null;
  created_at: string;
};

type ToolExchange = { name: string; arguments: string; result: { output: string; success: boolean } };

function toolsFromMessage(message: PersistedMessage): ToolExchange[] {
  const raw = message.parts[0]?.metadata?.tool_exchanges;
  if (!Array.isArray(raw)) return [];
  return raw.filter((item): item is ToolExchange =>
    typeof item === "object" && item !== null &&
    typeof item.name === "string" && typeof item.arguments === "string" &&
    typeof item.result?.output === "string" && typeof item.result?.success === "boolean");
}

function textFromMessage(message: PersistedMessage): string {
  return message.parts
    .filter((part) => part.type === "text")
    .map((part) => typeof part.payload.text === "string" ? part.payload.text : "")
    .join("");
}

export default function SessionsPage() {
  const [sessionInput, setSessionInput] = useState("");
  const [selectedSession, setSelectedSession] = useState<SessionInfo | null>(null);
  const [messages, setMessages] = useState<Array<{ id: string; role: string; content: string; tools: ToolExchange[]; interrupted?: boolean }>>([]);
  const [sessions, setSessions] = useState<SessionInfo[]>([]);
  const [workflowRuns, setWorkflowRuns] = useState<WorkflowRun[]>([]);
  const [listLoading, setListLoading] = useState(true);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    async function loadSessions() {
      try {
        const data = { items: await pagedItems<SessionInfo>(`${API_BASE_URL}/v1/projects/${getProjectId()}/sessions`) };
        setSessions(data.items);
      } catch (caught) {
        setError(caught instanceof Error ? caught.message : "Unable to load sessions");
      } finally {
        setListLoading(false);
      }
    }
    void loadSessions();
  }, []);

  async function handleLookup(idToLookup?: string) {
    const targetId = (idToLookup || sessionInput).trim();
    if (!targetId) return;

    setLoading(true);
    setError("");
    setSelectedSession(null);
    setMessages([]);
    setWorkflowRuns([]);

    try {
      const [sessRes, msgRes] = await Promise.all([
        fetch(`${API_BASE_URL}/v1/projects/${getProjectId()}/sessions/${targetId}`),
        pagedItems<PersistedMessage>(`${API_BASE_URL}/v1/projects/${getProjectId()}/sessions/${targetId}/messages`),
      ]);

      if (!sessRes.ok) {
        throw new Error(`Session not found (${sessRes.status})`);
      }

      const sessData: SessionInfo = await sessRes.json();
      setSelectedSession(sessData);

      {
        const msgData = { items: msgRes };
        setMessages(msgData.items.map((message) => ({
          id: message.id,
          role: message.role,
          content: textFromMessage(message),
          interrupted: message.status === "interrupted",
          tools: toolsFromMessage(message),
        })));
      }
      if (sessData.workflow_version_id) {
        const runsResponse = await fetch(`${API_BASE_URL}/v1/projects/${getProjectId()}/sessions/${targetId}/workflow-runs`);
        if (!runsResponse.ok) throw new Error(`Unable to load workflow progress (${runsResponse.status})`);
        const runs: { items: WorkflowRun[] } = await runsResponse.json();
        setWorkflowRuns(runs.items);
      }
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Unable to load session");
    } finally {
      setLoading(false);
    }
  }

  return (
    <DashboardShell showCreateAgent={false}>
      <div className="mx-auto max-w-[1100px] px-8 py-10">
        <div className="mb-8 flex items-center justify-between">
          <div>
            <h1 className="text-[26px] font-semibold tracking-[-0.04em]">
              Sessions
            </h1>
            <p className="mt-1 text-[13px] text-neutral-500">
              Inspect persisted sessions, transcripts, and agent turns.
            </p>
          </div>

          <Link
            href="/agents"
            className="flex h-9 items-center gap-1.5 rounded-lg bg-neutral-950 px-3.5 text-[12px] font-medium text-white transition-colors hover:bg-neutral-800"
          >
            <ArrowUpRight className="h-3.5 w-3.5" />
            Browse agents
          </Link>
        </div>

        <section className="mb-6 rounded-xl border border-neutral-200 bg-white p-5">
          <h2 className="mb-3 text-[13px] font-semibold">Recent sessions</h2>
          {listLoading ? <p className="text-[12px] text-neutral-500">Loading sessions…</p> :
            sessions.length === 0 ? <p className="text-[12px] text-neutral-500">No sessions yet.</p> :
            <div className="divide-y divide-neutral-100">
              {sessions.map((session) => (
                <div key={session.id} className="flex items-center justify-between gap-3 py-3 text-[12px]">
                  <button type="button" onClick={() => { setSessionInput(session.id); void handleLookup(session.id); }} className="min-w-0 flex-1 text-left hover:underline">
                    <span className="font-mono text-neutral-800">{session.id.slice(0, 8)} · {session.channel}</span>
                    <span className="ml-3 capitalize text-neutral-500">{session.status}</span>
                  </button>
                  <Link href={`/agents/${session.agent_id}/playground?session=${session.id}`} className="shrink-0 rounded border px-2 py-1 font-medium hover:bg-neutral-50">Open</Link>
                </div>
              ))}
            </div>}
        </section>

        {/* Lookup session bar */}
        <div className="mb-6 rounded-xl border border-neutral-200 bg-white p-5">
          <label className="mb-2 block text-[12px] font-medium text-neutral-700">
            Lookup Session by ID
          </label>
          <div className="flex gap-3">
            <div className="relative flex-1">
              <Search className="absolute left-3 top-2.5 h-4 w-4 text-neutral-400" />
              <input
                type="text"
                placeholder="Enter session UUID (e.g. from playground or worker)..."
                value={sessionInput}
                onChange={(e) => setSessionInput(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && handleLookup()}
                className="h-10 w-full rounded-lg border border-neutral-300 bg-white pl-9 pr-3 text-[13px] font-mono outline-none focus:border-neutral-500 focus:ring-2 focus:ring-neutral-100"
              />
            </div>
            <button
              onClick={() => handleLookup()}
              disabled={loading || !sessionInput.trim()}
              className="flex h-10 items-center gap-1.5 rounded-lg bg-neutral-950 px-4 text-[12px] font-medium text-white transition-colors hover:bg-neutral-800 disabled:bg-neutral-200"
            >
              {loading ? "Searching..." : "Inspect"}
            </button>
          </div>

          {error && (
            <p className="mt-3 text-[12px] text-red-600">{error}</p>
          )}
        </div>

        {selectedSession ? (
          <div className="space-y-6">
            <div className="rounded-xl border border-neutral-200 bg-white p-6">
              <div className="flex items-center justify-between border-b border-neutral-100 pb-4">
                <div>
                  <span className="font-mono text-[11px] uppercase tracking-wider text-neutral-400">
                    Session details
                  </span>
                  <h3 className="mt-1 font-mono text-[15px] font-semibold text-neutral-900">
                    {selectedSession.id}
                  </h3>
                </div>
                <span className="rounded-full border border-neutral-200 bg-neutral-50 px-3 py-1 text-[11px] font-medium text-neutral-700 capitalize">
                  {selectedSession.status}
                </span>
              </div>

              <div className="mt-4 grid grid-cols-2 gap-4 text-[12px] sm:grid-cols-4">
                <div>
                  <span className="text-neutral-400">Channel</span>
                  <p className="font-medium text-neutral-800 capitalize">
                    {selectedSession.channel}
                  </p>
                </div>
                <div>
                  <span className="text-neutral-400">Agent ID</span>
                  <p className="font-mono text-[11px] text-neutral-800 truncate">
                    {selectedSession.agent_id}
                  </p>
                </div>
                <div>
                  <span className="text-neutral-400">Created At</span>
                  <p className="font-medium text-neutral-800">
                    {new Date(selectedSession.started_at).toLocaleString()}
                  </p>
                </div>
                <div>
                  <span className="text-neutral-400">Last activity</span>
                  <p className="font-medium text-neutral-800">{selectedSession.updated_at ? new Date(selectedSession.updated_at).toLocaleString() : "—"}</p>
                </div>
                <div><span className="text-neutral-400">Pinned agent version</span><p className="break-all font-mono text-[11px]">{selectedSession.agent_version_id ?? "—"}</p></div>
                <div><span className="text-neutral-400">Pinned workflow version</span><p className="break-all font-mono text-[11px]">{selectedSession.workflow_version_id ?? "None"}</p></div>
                <div><span className="text-neutral-400">Created by</span><p className="break-all font-mono text-[11px]">{selectedSession.created_by ?? "Unknown"}</p></div>
              </div>
              {selectedSession.error_code && <p role="alert" className="mt-4 text-sm text-red-700">{selectedSession.error_code.replaceAll("_", " ")}</p>}
              <Link href={`/agents/${selectedSession.agent_id}/playground?session=${selectedSession.id}`} className="mt-4 inline-flex rounded border px-3 py-2 text-sm font-medium hover:bg-neutral-50">{selectedSession.status === "paused" ? "Open and resume" : "Open in Playground"}</Link>
            </div>

            {selectedSession.workflow_version_id && <div className="rounded-xl border border-neutral-200 bg-white p-6">
              <h4 className="text-[13px] font-semibold text-neutral-900">Workflow runs</h4>
              {workflowRuns.length === 0 ? <p className="mt-3 text-sm text-neutral-500">No workflow turns have run yet.</p> : <ul className="mt-3 space-y-3">{workflowRuns.map((run) => <li key={run.id} className="rounded border p-3 text-xs">
                <div className="flex flex-wrap justify-between gap-2"><span className="font-mono">{run.id.slice(0, 8)}</span><span className="capitalize">{run.status}</span></div>
                <p className="mt-2 text-neutral-600">Completed: {run.completed_node_ids.join(" → ") || "None"}</p>
                {run.current_node_id && <p className="mt-1 text-neutral-600">Next: {run.current_node_id}</p>}
                {run.error_code && <p role="alert" className="mt-1 text-red-700">{run.error_code.replaceAll("_", " ")}</p>}
              </li>)}</ul>}
            </div>}

            {/* Transcript Messages */}
            <div className="rounded-xl border border-neutral-200 bg-white p-6">
              <h4 className="text-[13px] font-semibold text-neutral-900">
                Turn Transcript
              </h4>

              {messages.length === 0 ? (
                <p className="mt-4 text-[12px] text-neutral-500">
                  No turn messages recorded for this session yet.
                </p>
              ) : (
                <div className="mt-4 space-y-3">
                  {messages.map((m) => (
                    <div
                      key={m.id}
                      className="rounded-lg border border-neutral-100 bg-neutral-50/50 p-3.5 text-[12px]"
                    >
                      <div className="mb-1 font-medium capitalize text-neutral-500 text-[11px]">
                        {m.role}
                      </div>
                      <p className="leading-relaxed text-neutral-800 whitespace-pre-wrap">
                        {m.interrupted && <span className="mb-2 block text-xs font-medium">Interrupted delivery — generated text may not have been heard.</span>}
                        {m.content}
                      </p>
                      {m.tools.map((tool, index) => (
                        <div key={`${tool.name}-${index}`} className="mt-2 rounded border border-neutral-200 bg-white p-2 font-mono text-[11px]">
                          <p>Tool: {tool.name} · {tool.result.success ? "succeeded" : "failed"}</p>
                          <p>Arguments: {tool.arguments}</p>
                          <p>Result: {tool.result.output.slice(0, 2000)}{tool.result.output.length > 2000 ? "…" : ""}</p>
                        </div>
                      ))}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        ) : (
          <div className="rounded-xl border border-neutral-200 bg-white p-12 text-center">
            <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-neutral-100 text-neutral-400">
              <MessageSquare className="h-5 w-5" />
            </div>
            <h3 className="mt-4 text-[15px] font-medium text-neutral-900">
              Session Inspector
            </h3>
            <p className="mx-auto mt-1 max-w-sm text-[12px] text-neutral-500 leading-relaxed">
              Enter a session UUID above or test an agent in the playground to inspect live voice session turns and transcripts.
            </p>
          </div>
        )}
      </div>
    </DashboardShell>
  );
}
